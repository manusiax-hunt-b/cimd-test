#!/usr/bin/env python3
"""U-02 cross-repo probe (cimd-test, org workspace): reuse repo-b1 discriminators with own body."""
import json, os, time, http.client, base64, urllib.parse

HOST = "actions.macroscope.com"
REPO = "manusiax-hunt-b/cimd-test"
PR = dict(commit="6f4d13757832bee06c453a228e04138b40e6b664",
          base="92877aec102a8f863437cecd4abc054264ec8277", pullRequest=1)
ABSENT = object()
V1 = "v1"


def log(kind, **kw):
    print("U02X|" + kind + "|" + json.dumps(kw, sort_keys=True, default=str), flush=True)


def do_http(method, path, body=None, token=None, hdrs_extra=None):
    hdrs = {"Accept": "application/json", "User-Agent": "u02-probe"}
    if token:
        hdrs["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    if hdrs_extra:
        hdrs.update(hdrs_extra)
    time.sleep(0.4)
    try:
        conn = http.client.HTTPSConnection(HOST, 443, timeout=45)
        conn.request(method, path, body=data, headers=hdrs)
        r = conn.getresponse()
        raw = r.read().decode("utf-8", "replace")
        conn.close()
        out = {"st": r.status, "text": raw}
        try:
            out["js"] = json.loads(raw)
        except Exception:
            out["js"] = None
        return out
    except Exception as e:
        return {"st": -1, "err": str(e)[:300], "text": "", "js": None}


def mint(aud="macroscope"):
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    sep = "&" if "?" in url else "?"
    u = urllib.parse.urlparse(url + sep + "audience=" + aud)
    conn = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=40)
    conn.request("GET", u.path + ("?" + u.query if u.query else ""), headers={
        "Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"],
        "Accept": "application/json", "User-Agent": "u02"})
    r = conn.getresponse()
    t = r.read().decode()
    conn.close()
    if r.status != 200:
        raise RuntimeError("oidc %s %s" % (r.status, t[:200]))
    return json.loads(t)["value"]


def claims(tok):
    try:
        p = tok.split(".")[1]
        p += "=" * (-len(p) % 4)
        d = json.loads(base64.urlsafe_b64decode(p))
        return {k: d.get(k) for k in ("sub", "workspacePk", "aud", "exp", "iat", "repository")}
    except Exception:
        return {}


def mk(d):
    return {"repository": REPO, "review": {"kind": "approvability"}, "commit": PR["commit"],
            "base": PR["base"], "pullRequest": PR["pullRequest"], "idempotencyDiscriminator": d}


def post(label, disc, version=V1):
    v = None if version is ABSENT else version
    hx = {} if v is None else {"X-Macroscope-Action-Version": v}
    res = do_http("POST", "/api/v1/github-actions/agent-runs", mk(disc), oidc, hx)
    js = res.get("js") or {}
    rid, jt = js.get("runId"), js.get("jobToken")
    log(label, st=res["st"], disc=disc, version=("<absent>" if v is None else v),
        runId=rid, jt_len=(len(jt) if jt else 0), jt_claims=(claims(jt) if jt else None),
        body=(res.get("text") or "")[:400], err=res.get("err"))
    return res, rid, jt


def wait_terminal(label, rid, jt, version=V1):
    for i in range(10):
        time.sleep(2.2)
        hx = {} if version is ABSENT else {"X-Macroscope-Action-Version": version}
        res = do_http("GET", "/api/v1/github-actions/agent-runs/" + rid, None, jt, hx)
        t = res.get("text") or ""
        log(label + ".poll%d" % i, rid=rid, st=res["st"], body=t[:250], err=res.get("err"))
        if res["st"] == 200 and any(('"status":"' + s + '"') in t for s in ("failed", "cancelled", "succeeded", "completed")):
            return res
    return res


if __name__ == "__main__":
    ts = int(time.time())
    log("start", ts=ts, repo=os.environ.get("GITHUB_REPOSITORY"))
    oidc = mint()
    log("oidc", claims=claims(oidc))
    # 1. repo-b1 runs exist with these discriminators (created by u02 xrepo_create, v1 header):
    #    - u02-xreposhared-a (v1), u02-xreposhared-b (v1), u02-xreposhared-nover (v1)
    for lbl, disc, ver in [("reuse_b1_a_v1", "u02-xreposhared-a", V1),
                           ("reuse_b1_b_v0", "u02-xreposhared-b", "v0"),
                           ("reuse_b1_nover_absent", "u02-xreposhared-nover", ABSENT)]:
        res, rid, jt = post(lbl, disc, ver)
        if rid:
            wait_terminal(lbl, rid, jt, V1)
    # 2. own cimd run with discriminator C for the reverse test (repo-b1 reuses it next)
    res, rid, jt = post("create_c", "u02-xreposhared-c", V1)
    if rid:
        wait_terminal("create_c", rid, jt, V1)
    # 3. own control, fresh discriminator
    res, rid, jt = post("own_control", "u02-cimd-own-%d" % ts, V1)
    if rid:
        wait_terminal("own_control", rid, jt, V1)
    log("done")
