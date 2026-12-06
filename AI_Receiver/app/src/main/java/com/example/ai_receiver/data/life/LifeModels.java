package com.example.ai_receiver.data.life;

import com.google.gson.annotations.SerializedName;
import com.example.ai_receiver.data.ServerPayload;

import java.util.Collections;
import java.util.List;

/** DTOs that mirror the stable fields of /api/life/timeline responses. */
public final class LifeModels {
    private LifeModels() {
    }

    public static class TimelineNode {
        public String id = "";
        @SerializedName("event_date") public String eventDate = "";
        @SerializedName("time_start") public String timeStart = "";
        @SerializedName("time_end") public String timeEnd = "";
        @SerializedName("start_minutes") public int startMinutes;
        @SerializedName("end_minutes") public int endMinutes;
        public String text = "";
        @SerializedName("text_preview") public String textPreview = "";
        public String kind = "";
        @SerializedName("color_index") public Integer colorIndex;
        @SerializedName("schedule_id") public String scheduleId = "";
        @SerializedName("schedule_status") public String scheduleStatus = "";
    }

    public static class TimelineDay {
        @SerializedName("event_date") public String eventDate = "";
        public List<TimelineNode> nodes = Collections.emptyList();
        public int count;
    }

    public static class TimelineResponse implements ServerPayload {
        public boolean ok;
        public String error = "";
        @SerializedName("event_date") public String eventDate = "";
        @SerializedName("start_date") public String startDate = "";
        @SerializedName("end_date") public String endDate = "";
        public List<TimelineNode> nodes = Collections.emptyList();
        public List<TimelineDay> days = Collections.emptyList();
        public int count;
        @SerializedName("unprocessed_planned") public int unprocessedPlanned;

        @Override
        public boolean isServerSuccess() {
            return ok;
        }
    }

    public static class TimelineNodeRequest {
        @SerializedName("event_date") public String eventDate;
        @SerializedName("time_start") public String timeStart;
        @SerializedName("time_end") public String timeEnd;
        public String text;
        @SerializedName("color_index") public Integer colorIndex;

        public TimelineNodeRequest(String eventDate, String timeStart, String timeEnd, String text, Integer colorIndex) {
            this.eventDate = eventDate;
            this.timeStart = timeStart;
            this.timeEnd = timeEnd;
            this.text = text;
            this.colorIndex = colorIndex;
        }
    }

    public static class TimelineMutationResponse implements ServerPayload {
        public boolean ok;
        public String error = "";
        @SerializedName("event_date") public String eventDate = "";
        public TimelineNode node;
        public String deleted = "";

        @Override
        public boolean isServerSuccess() {
            return ok;
        }
    }
}
