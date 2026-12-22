import importlib.util, os, time
os.environ.setdefault("MCP_TOKEN_FILE", "/dev/null")
spec = importlib.util.spec_from_file_location("morador", "morador.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
assert m.VERSION == 8
calls = []
class FakeMCP:
    def tool(self, name, args=None):
        calls.append((name, args))
        if name == "list_windows":
            return {"ok": True, "images": [], "texts": [
                '{"windows":[{"title":"OpenBot","bounds":'
                '{"x":0,"y":40,"width":1920,"height":1160}}]}']}
        if name == "focused_window":
            return {"ok": True, "images": [], "texts": [
                '{"focused_window":{"title":"OpenBot","bounds":'
                '{"x":0,"y":40,"width":1920,"height":1160}}}']}
        if name == "get_app_state":
            tree = [{"name": "frame", "role": "frame", "index": i}
                    for i in range(4)]
            import json
            return {"ok": True, "images": [], "texts": [
                json.dumps({"accessibility_tree": tree,
                            "snapshot_id": "s1"})]}
        return {"ok": True, "texts": ["ok"], "images": []}
m.mcp = FakeMCP()
# Esqueleto: 1 leitura, sem arvore cheia, sem retry de 5s
t0 = time.time()
r = m.run_step({"click_text": {"window_title": "OpenBot",
                               "text": "Pesquisar",
                               "timeout_ms": 5000,
                               "ocr_fallback": False}})
dt = time.time() - t0
assert not r["ok"] and r["skeleton"] and r["nodes"] == 4, r
assert dt < 0.5, dt
assert [c[0] for c in calls].count("get_app_state") == 1, calls
# Mouse direto relativo a janela, zero captura
m.invalidate_caches(); calls.clear()
r = m.run_step({"mouse_click": {"window": "OpenBot", "x": 200, "y": 100,
                                "require_focus": "OpenBot"}})
assert r["ok"] and r["point"] == [200, 140] and r["captures"] == 0, r
assert ("click", {"x": 200, "y": 140}) in calls, calls
r = m.run_step({"scroll": {"window": "OpenBot", "x": 300, "y": 600,
                           "dy": -600}})
assert r["ok"] and r["captures"] == 0, r
# wait_change: teto de capturas, poll minimo
hashes = iter(["a"] * 20)
m.region_hash = lambda *a: next(hashes)
t0 = time.time()
r = m.run_step({"wait_change": {"crop": [0, 0, 10, 10],
                                "timeout_ms": 10000, "poll_ms": 10,
                                "max_captures": 3}})
assert not r["ok"] and r["captures"] == 3, r
assert time.time() - t0 >= 0.5, "poll minimo 250ms"
print("test_v8 ok: esqueleto sem retry, mouse direto, wait_change teto")
