package com.example.ai_receiver.ui.agentworkbench;

public class WorkbenchMessage {
    public final String id;
    public final String role;
    public final String content;
    public final String meta;
    public final String avatarUrl;
    public final String status;
    public final String runId;
    public final boolean stoppable;

    public WorkbenchMessage(String id, String role, String content, String meta, String avatarUrl, String status) {
        this(id, role, content, meta, avatarUrl, status, "", false);
    }

    public WorkbenchMessage(String id, String role, String content, String meta, String avatarUrl,
                            String status, String runId, boolean stoppable) {
        this.id = id;
        this.role = role;
        this.content = content;
        this.meta = meta;
        this.avatarUrl = avatarUrl;
        this.status = status;
        this.runId = runId;
        this.stoppable = stoppable;
    }

    public boolean isUser() {
        return "user".equals(role);
    }
}