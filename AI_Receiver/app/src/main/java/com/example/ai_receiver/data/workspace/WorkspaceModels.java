package com.example.ai_receiver.data.workspace;

import com.google.gson.annotations.SerializedName;
import com.example.ai_receiver.data.ServerPayload;

import java.util.Collections;
import java.util.List;

/** DTOs for the metadata returned by the mobile workspace API. */
public final class WorkspaceModels {
    private WorkspaceModels() {
    }

    public static class FileItem {
        public String path = "";
        public String name = "";
        @SerializedName("dir") public String directory = "";
        public String category = "";
        public long size;
        @SerializedName("modified_at") public String modifiedAt = "";
        @SerializedName("recent_imported_at") public String recentImportedAt = "";
        public String summary = "";
        @SerializedName("can_archive") public boolean canArchive;
    }

    public static class FileListResponse {
        public List<FileItem> items = Collections.emptyList();
        public List<String> directories = Collections.emptyList();
        @SerializedName("selected_dir") public String selectedDirectory = "";
        @SerializedName("selected_scope") public String selectedScope = "";
        public int total;
        public String error = "";
    }

    public static class Zone {
        public String key = "";
        public String label = "";
        public int count;
    }

    public static class OverviewResponse implements ServerPayload {
        public boolean success;
        public List<Zone> zones = Collections.emptyList();
        @SerializedName("total_files") public int totalFiles;
        @SerializedName("total_size_mb") public double totalSizeMb;
        public String error = "";

        @Override
        public boolean isServerSuccess() {
            return success;
        }
    }

    public static class ArchiveRequest {
        public final String path;

        public ArchiveRequest(String path) {
            this.path = path;
        }
    }

    public static class MutationResponse implements ServerPayload {
        public boolean success;
        public String path = "";
        public String error = "";
        public String message = "";

        @Override
        public boolean isServerSuccess() {
            return success;
        }
    }
}
