package com.example.ai_receiver.ui.timeline;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

/**
 * Light timeline node for list UI — prefer {@link #textPreview} over full text.
 */
public class TimelineNode {
    public String id;
    public String eventDate;
    public String timeStart;
    public String timeEnd;
    public int startMinutes;
    public int endMinutes;
    public String kind;
    public String scheduleId;
    public String scheduleStatus;
    public String affairs;
    /** Truncated preview for axis cards (never show full body on list). */
    public String textPreview;
    /** Full text only when fetched for edit. */
    @Nullable
    public String text;
    public int colorIndex;
    public int mediaCount;

    public boolean isPlanned() {
        return "planned".equals(kind);
    }

    public boolean isUnfilledPlanned() {
        return isPlanned() && (scheduleStatus == null || scheduleStatus.isEmpty() || "planned".equals(scheduleStatus));
    }

    public boolean isCancelledPlanned() {
        return isPlanned() && "cancelled".equals(scheduleStatus);
    }

    @NonNull
    public String displayPreview() {
        if (isCancelledPlanned()) {
            String title = affairs != null && !affairs.isEmpty() ? affairs : (textPreview != null ? textPreview : "日程");
            return "已取消 · " + title;
        }
        if (isUnfilledPlanned()) {
            String title = affairs != null && !affairs.isEmpty() ? affairs : "日程";
            return "预定 · " + title;
        }
        if (textPreview != null && !textPreview.isEmpty()) {
            return textPreview;
        }
        if (text != null && !text.isEmpty()) {
            String body = text.replaceAll("\\s+", " ").trim();
            if (body.length() <= 28) return body;
            return body.substring(0, 27) + "…";
        }
        if (mediaCount > 0) {
            return "图片 ×" + mediaCount;
        }
        return "空片段";
    }
}
