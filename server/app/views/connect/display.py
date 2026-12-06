"""Account data deletion for the mobile client."""
from __future__ import annotations

from quart import jsonify

from server.app.core_tool.core.main_manager.SQLite_manage import delete_account_record
from server.app.views.connect._common import mod, record_api_call


@mod.route("/deleteAccountData/<int:record_id>", methods=["DELETE"])
@record_api_call
async def delete_account_data(record_id):
    try:
        result = delete_account_record(record_id)
        if result:
            return jsonify({"status": "success", "message": "Account data deleted"}), 200
        return jsonify({"status": "error", "message": "Failed to delete data"}), 500
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

