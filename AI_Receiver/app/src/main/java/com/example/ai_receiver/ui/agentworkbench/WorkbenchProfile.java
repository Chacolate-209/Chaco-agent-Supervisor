package com.example.ai_receiver.ui.agentworkbench;

import org.json.JSONArray;
import org.json.JSONObject;

public class WorkbenchProfile {
    public final String id;
    public final String name;
    public final String subtitle;
    public final String avatarUrl;
    public final String coreGoal;
    public final String conversationId;

    public WorkbenchProfile(String id, String name, String subtitle, String avatarUrl, String coreGoal, String conversationId) {
        this.id = id;
        this.name = name;
        this.subtitle = subtitle;
        this.avatarUrl = avatarUrl;
        this.coreGoal = coreGoal;
        this.conversationId = conversationId;
    }

    public static WorkbenchProfile fromJson(JSONObject object) {
        String id = object.optString("id", "").trim();
        String name = object.optString("name", id).trim();
        JSONObject avatar = object.optJSONObject("avatar");
        String avatarUrl = object.optString("avatar_url", "").trim();
        if (avatarUrl.isEmpty() && avatar != null) {
            avatarUrl = avatar.optString("url", "").trim();
        }
        String coreGoal = object.optString("core_goal", object.optString("task_template", "")).trim();
        String conversationId = object.optString("conversation_id", "").trim();
        return new WorkbenchProfile(id, name.isEmpty() ? id : name, buildSubtitle(object), avatarUrl, coreGoal, conversationId);
    }

    private static String buildSubtitle(JSONObject object) {
        int taskCount = arrayLength(object, "task_goals");
        int skillCount = arrayLength(object, "selected_skill_ids");
        if (skillCount == 0) {
            skillCount = arrayLength(object, "skills");
        }
        int toolCount = arrayLength(object, "allowed_tool_keys");
        StringBuilder builder = new StringBuilder();
        appendPart(builder, taskCount, "模块");
        appendPart(builder, skillCount, "skills");
        appendPart(builder, toolCount, "tools");
        return builder.length() == 0 ? "未配置能力" : builder.toString();
    }

    private static int arrayLength(JSONObject object, String key) {
        JSONArray array = object.optJSONArray(key);
        if (array != null) {
            return array.length();
        }
        String text = object.optString(key, "").trim();
        if (text.isEmpty()) {
            return 0;
        }
        return text.split("[\\n,，]").length;
    }

    private static void appendPart(StringBuilder builder, int count, String label) {
        if (count <= 0) {
            return;
        }
        if (builder.length() > 0) {
            builder.append(" · ");
        }
        builder.append(count).append(' ').append(label);
    }
}