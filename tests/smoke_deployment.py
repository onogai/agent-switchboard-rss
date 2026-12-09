#!/usr/bin/env python3
"""Real RSS package deployment; disposable Docker, no external feed requests."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.request import urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.switchboard.addon.state"
CHECK = """
import asyncio,json,sys
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
p=json.load(sys.stdin)
endpoint=p["endpoint"]
token=Path("/run/secrets/rss-mcp-token").read_text().strip()
request={"jsonrpc":"2.0","id":1,"method":"initialize","params":{
    "protocolVersion":"2025-06-18","capabilities":{},
    "clientInfo":{"name":"native-smoke","version":"1"}}}
for wrong in (None,"invalid",p.get("other_token")):
    headers={"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
    if wrong is not None:
        headers["Authorization"]="Bearer "+wrong
    try:
        urlopen(Request(endpoint,data=json.dumps(request).encode(),headers=headers),timeout=5)
    except HTTPError as exc:
        assert exc.code==401,exc.code
    else:
        raise AssertionError("Invalid bearer accepted")
async def main():
    async with Client(StreamableHttpTransport(endpoint,headers={"Authorization":"Bearer "+token}),timeout=15) as client:
        assert {t.name for t in await client.list_tools()}=={
            "list_sources","get_headlines","search_news","read_articles",
            "ack_headlines","manage_sources","manage_groups"}
        if p.get("create"):
            await client.call_tool("manage_sources",{"action":"upsert","source_id":p["create"],
                "kind":"google_news","query":"native deployment fixture"})
        result=await client.call_tool("list_sources",{})
        assert [s["id"] for s in result.structured_content["sources"]]==p["expected"]
asyncio.run(main())
"""


def run(*args, env=None, data=None, fail=False):
    result = subprocess.run([str(a) for a in args], cwd=ROOT, env=env, input=data,
                            text=True, capture_output=True, timeout=600)
    if bool(result.returncode) != fail:
        # Never print arbitrary MCP response/credential-bearing diagnostics.
        raise RuntimeError(f"{Path(args[0]).name} exit {result.returncode}, expected failure={fail}")
    return result.stdout.strip()


def containers(name):
    ids = run("docker", "ps", "-aq", "--filter",
              f"label=com.docker.compose.project={name}").split()
    return json.loads(run("docker", "inspect", *ids)) if ids else []


def service(name, state, network, *, standalone=False):
    rows = containers(name)
    assert len(rows) == 1
    row = rows[0]
    assert row["State"]["Health"]["Status"] == "healthy"
    assert row["Config"]["Labels"][LABEL] == str(state)
    assert row["Config"]["User"] == f"{os.getuid()}:{os.getgid()}"
    assert row["Config"]["Labels"]["com.docker.compose.service"] == name
    assert row["HostConfig"]["ReadonlyRootfs"]
    assert row["HostConfig"]["CapDrop"] == ["ALL"]
    assert not row["HostConfig"]["Privileged"]
    assert "no-new-privileges:true" in row["HostConfig"]["SecurityOpt"]
    mounts = {m["Destination"]: m for m in row["Mounts"] if m["Type"] != "tmpfs"}
    assert set(mounts) == {"/data", "/run/secrets/rss-mcp-token"}
    assert mounts["/data"]["Source"] == str(state / "data")
    assert mounts["/data"]["RW"]
    assert mounts["/run/secrets/rss-mcp-token"]["Source"] == str(state / "secrets/mcptoken")
    assert not mounts["/run/secrets/rss-mcp-token"]["RW"]
    assert name in row["NetworkSettings"]["Networks"][network]["Aliases"]
    ports = row["NetworkSettings"]["Ports"]
    if standalone:
        assert ports["8775/tcp"] == [{"HostIp": "127.0.0.1", "HostPort": "8775"}]
    else:
        assert not any(ports.values())
    return row["Id"]


def deploy(name, state, network, *, standalone=False, fail=False):
    env = os.environ | {"SWITCHBOARD_ADDON_INSTANCE_NAME": name,
                        "SWITCHBOARD_ADDON_STATE_DIR": str(state),
                        "SWITCHBOARD_NETWORK": network,
                        "HOST_UID": str(os.getuid()), "HOST_GID": str(os.getgid())}
    run(ROOT / ("install_standalone.sh" if standalone else "install_addon.sh"),
        env=env, fail=fail)


def check(name, state, network, expected, *, create=None, other_token=None, standalone=False):
    container = service(name, state, network, standalone=standalone)
    endpoint = "http://" + name + ":8775/mcp"
    run("docker", "exec", "-i", container, "python", "-c", CHECK,
        data=json.dumps(dict(endpoint=endpoint, expected=expected, create=create,
                             other_token=other_token)))


def main():
    if os.environ.get("SWITCHBOARD_TEST_DEPLOYMENT_DOCKER") != "1":
        raise RuntimeError("Explicit disposable Docker test opt-in required")
    assert os.getuid() > 0 and os.getgid() > 0
    assert not run("docker", "ps", "-aq") and not run("docker", "volume", "ls", "-q")
    prefix = "rssci" + uuid4().hex[:8]
    a, b, standalone = prefix + "a", prefix + "b", prefix + "s"
    network, standalone_network = prefix + "net", prefix + "standalone"
    with tempfile.TemporaryDirectory(prefix="rss-deploy-") as directory:
        root = Path(directory)
        states = {name: root / name for name in (a, b, standalone)}
        run("docker", "network", "create", network)
        try:
            deploy(a, states[a], network)
            deploy(b, states[b], network)
            token_a = (states[a] / "secrets/mcptoken").read_text()
            token_b = (states[b] / "secrets/mcptoken").read_text()
            assert token_a != token_b
            check(a, states[a], network, ["first"], create="first", other_token=token_b.strip())
            check(b, states[b], network, [], other_token=token_a.strip())
            b_id = service(b, states[b], network)
            run("docker", "stop", service(a, states[a], network))
            deploy(a, states[a], network)
            check(a, states[a], network, ["first"])
            assert (states[a] / "secrets/mcptoken").read_text() == token_a
            assert service(b, states[b], network) == b_id
            print("PASS two integrated package instances; distinct credentials, isolated routing/state, stopped redeploy")
            deploy(standalone, states[standalone], standalone_network, standalone=True)
            with urlopen("http://127.0.0.1:8775/health", timeout=5) as response:
                assert response.status == 200
            check(standalone, states[standalone], standalone_network, ["local"],
                  create="local", standalone=True)
            deploy(standalone, states[standalone], standalone_network, standalone=True)
            check(standalone, states[standalone], standalone_network, ["local"], standalone=True)
            print("PASS standalone entry point, loopback and retained catalog")
            run("docker", "stop", service(a, states[a], network))
            token_file = states[a] / "secrets/mcptoken"
            token_file.rename(token_file.with_suffix(".saved"))
            deploy(a, states[a], network, fail=True)
            assert not token_file.exists()
            token_file.with_suffix(".saved").rename(token_file)
            db = states[a] / "data/rss.sqlite3"
            db.rename(db.with_suffix(".saved"))
            deploy(a, states[a], network, fail=True)
            assert not db.exists()
            db.with_suffix(".saved").rename(db)
            deploy(a, states[a], network)
            check(a, states[a], network, ["first"])
            print("PASS missing retained credential/database rejected; corrected retry")
        finally:
            for name, state in states.items():
                for row in containers(name):
                    assert row["Config"]["Labels"][LABEL] == str(state)
                    run("docker", "rm", "-f", "-v", row["Id"])
            names = run("docker", "network", "ls", "--format", "{{.Name}}").splitlines()
            for item in (network, standalone_network):
                if item in names:
                    run("docker", "network", "rm", item)
            assert not run("docker", "ps", "-aq") and not run("docker", "volume", "ls", "-q")


if __name__ == "__main__":
    main()
