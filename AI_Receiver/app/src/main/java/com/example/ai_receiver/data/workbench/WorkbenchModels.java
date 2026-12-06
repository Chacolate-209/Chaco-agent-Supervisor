package com.example.ai_receiver.data.workbench;

import com.google.gson.annotations.SerializedName;
import com.example.ai_receiver.data.ServerPayload;

import java.util.Collections;
import java.util.List;

/** DTOs for role selection and asynchronous mobile workbench conversations. */
public final class WorkbenchModels {
    private WorkbenchModels() {
    }

    public static class Profile {
        public String id = "";
        public String name = "";
        @SerializedName("core_goal") public String coreGoal = "";
        public String duties = "";
        @SerializedName("conversation_id") public String conversationId = "";
        @SerializedName("avatar_url") public String avatarUrl = "";
        public Avatar avatar;
    }

    public static class Avatar {
        public String url = "";
    }

    public static class ProfilesResponse implements ServerPayload {
        public boolean success;
        public String message = "";
        public List<Profile> profiles = Collections.emptyList();

        @Override
        public boolean isServerSuccess() {
            return success;
        }
    }

    public static class Conversation {
        @SerializedName("conversation_id") public String conversationId = "";
        public String title = "";
        @SerializedName("updated_at") public String updatedAt = "";
        @SerializedName("run_count") public int runCount;
        @SerializedName("latest_status") public String latestStatus = "";
    }

    public static class ConversationsResponse implements ServerPayload {
        public boolean success;
        public String message = "";
        public List<Conversation> conversations = Collections.emptyList();

        @Override
        public boolean isServerSuccess() {
            return success;
        }
    }

    public static class StopResponse implements ServerPayload {
        public boolean success;
        public String message = "";
        public Run run;

        @Override
        public boolean isServerSuccess() {
            return success;
        }
    }

    public static class Run {
        @SerializedName("run_id") public String runId = "";
        @SerializedName("conversation_id") public String conversationId = "";
        @SerializedName("user_message") public String userMessage = "";
        public String task = "";
        public String status = "";
        @SerializedName("created_at") public String createdAt = "";
        @SerializedName("updated_at") public String updatedAt = "";
        @SerializedName("final_answer") public String finalAnswer = "";
        @SerializedName("assistant_message") public String assistantMessage = "";
        @SerializedName("final_text") public String finalText = "";
        public String message = "";
        public String error = "";
        public String result = "";
    }

    public static class RunsResponse implements ServerPayload {
        public boolean success;
        public String message = "";
        public List<Run> runs = Collections.emptyList();

        @Override
        public boolean isServerSuccess() {
            return success;
        }
    }

    public static class RunRequest {
        @SerializedName("agent_id") public final String agentId;
        public final String message;
        @SerializedName("conversation_id") public final String conversationId;
        public final boolean synchronous;

        public RunRequest(String agentId, String message, String conversationId) {
            this.agentId = agentId;
            this.message = message;
            this.conversationId = conversationId;
            this.synchronous = false;
        }
    }

    public static class RunResponse implements ServerPayload {
        public boolean success;
        public String message = "";
        public Run run;

        @Override
        public boolean isServerSuccess() {
            return success;
        }
    }
}
