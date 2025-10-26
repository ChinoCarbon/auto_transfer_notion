from flask import Flask, jsonify, send_from_directory
import os, json

# 明确指定 static_folder
app = Flask(__name__, static_folder="static", static_url_path="/static")

@app.route("/")
def index():
    return send_from_directory("static", "index.html")

# ✅ 显式映射 /js 路径
@app.route("/js/<path:filename>")
def serve_js(filename):
    return send_from_directory("static/js", filename)

@app.route("/alerts")
def alerts():
    fpath = "logs/alerts.json"
    if not os.path.exists(fpath):
        return jsonify([])
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = []
    return jsonify(data)

if __name__ == "__main__":
    print("✅ Dashboard running at http://localhost:5001")
    app.run(host="0.0.0.0", port=5001, debug=True)

