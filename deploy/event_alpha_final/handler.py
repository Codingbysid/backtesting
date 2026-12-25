"""AWS entry point for the isolated Event Alpha V9.0 paper job. Not deployed by this task."""

from src.event_alpha_final.runner import main


def handler(event, context):
    phase = "daily"
    if isinstance(event, dict) and event.get("phase"):
        phase = str(event["phase"])
    main(["--phase", phase])
    return {"ok": True, "phase": phase, "real_money": False}
