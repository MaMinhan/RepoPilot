import json

from app.api.v1 import workbench


def test_persisted_history_survives_reopen_and_separates_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(workbench, "store", tmp_path / "runs.sqlite3")
    workbench.initialize()
    with workbench.database() as db:
        for task in ("one", "two"):
            db.execute("INSERT INTO runs(id,url,phase) VALUES (?,?,?)", (task, task, "初审"))
            db.execute("INSERT INTO events(run,payload) VALUES (?,?)",
                       (task, json.dumps({"kind": "tool", "run": task})))
    workbench.update("one", original='{"summary":"original"}', result='{"status":"revised"}', phase="已完成")
    workbench.initialize()
    saved = workbench.detail("one")
    assert saved["result"]["status"] == "revised"
    assert saved["original"]["summary"] == "original"
    assert saved["events"] == [{"kind": "tool", "run": "one"}]
    assert [r["id"] for r in workbench.history()] == ["two", "one"]
