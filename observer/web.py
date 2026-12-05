from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from time import monotonic

from .agent import AgentUnavailable, ObservationAgent, parse_day
from .domain import KST, SPECIES, species_label, utc_now
from .store import LIVE_SENSOR_WINDOW


def create_app(observer, *, mqtt_ws_port=None, llama_url=None, camera_label="모의 입력", pi=False):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024
    agent = ObservationAgent(observer.store, observer.agent_tracking, llama_url,
                             set_target=observer.agent_set_target,
                             remove_interest_species=observer.agent_remove_interest_species,
                             update_interest_species=observer.agent_update_interest_species)

    @app.errorhandler(ValueError)
    def invalid_input(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(AgentUnavailable)
    def agent_unavailable(error):
        return jsonify(error=str(error)), 503

    @app.get("/")
    def dashboard():
        labels = {name: species_label(name) for name in SPECIES}
        return render_template("dashboard.html", species=labels, mqtt_ws_port=mqtt_ws_port,
                               live_sensor_window=LIVE_SENSOR_WINDOW,
                               camera_label=camera_label, pi=pi,
                               exact_view=pi and request.args.get("view") == "detections",
                               agent_provider="Qwen" if llama_url else "모의 에이전트")

    @app.get("/api/performance")
    def performance():
        return observer.performance()

    @app.get("/video")
    def video():
        frames = observer.detection_frames if request.args.get("view") == "detections" else observer.frames
        return Response(frames.stream(), content_type="multipart/x-mixed-replace; boundary=frame",
                        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/observations/images/<filename>")
    def observation_photo(filename):
        return send_from_directory(observer.store.photos, filename)

    @app.get("/api/observations")
    def observations():
        day = parse_day(request.args.get("date"))
        species = request.args.get("species") or None
        if species is not None and species not in SPECIES:
            raise ValueError("지원하지 않는 동물 이름이에요.")
        rows = observer.store.observations(day, species)
        for row in rows:
            path = row.pop("jpeg_path")
            row["image_url"] = f"/observations/images/{path}" if path else None
        return {"date": day.isoformat(), "items": rows}

    @app.get("/api/sensors/history")
    def sensor_history():
        period = request.args.get("period", "live")
        if period == "live":
            return {"period": period, "items": observer.store.latest_samples()}
        if period not in {"day", "week", "month"}:
            raise ValueError("지원하지 않는 센서 조회 기간이에요.")
        return {"period": period, "items": observer.store.sensor_history(period, utc_now().astimezone(KST).date())}

    @app.post("/api/agent")
    def agent_request():
        payload = request.get_json()
        if not isinstance(payload, dict):
            raise ValueError("요청은 JSON 객체여야 해요.")
        started = monotonic()
        result = agent.request(payload.get("message"))
        result["elapsed_ms"] = round((monotonic() - started) * 1000)
        return result

    if mqtt_ws_port is None:
        @app.post("/api/demo/command")
        def demo_command():
            return observer.command(request.get_json())

        @app.get("/api/demo/state")
        def demo_state():
            return {**observer.snapshot(), "telemetry": observer.store.latest_samples(1)}

    return app
