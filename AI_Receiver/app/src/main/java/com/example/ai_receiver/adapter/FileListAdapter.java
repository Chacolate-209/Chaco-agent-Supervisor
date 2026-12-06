package com.example.ai_receiver.adapter;

import android.graphics.drawable.GradientDrawable;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.ai_receiver.R;

import java.util.ArrayList;
import java.util.List;

public class FileListAdapter extends RecyclerView.Adapter<FileListAdapter.ViewHolder> {

    public static class FileItem {
        public String path;
        public String name;
        public String dir;
        public long size;
        public String modifiedAt;
        public String category;
        public String description;
        public boolean canArchive;

        public FileItem(String path, String name, String dir, long size, String modifiedAt, String category) {
            this(path, name, dir, size, modifiedAt, category, "", false);
        }

        public FileItem(String path, String name, String dir, long size, String modifiedAt, String category, String description) {
            this(path, name, dir, size, modifiedAt, category, description, false);
        }

        public FileItem(String path, String name, String dir, long size, String modifiedAt, String category, String description, boolean canArchive) {
            this.path = path;
            this.name = name;
            this.dir = dir;
            this.size = size;
            this.modifiedAt = modifiedAt;
            this.category = category;
            this.description = description;
            this.canArchive = canArchive;
        }
    }

    public interface OnFileClickListener {
        void onFileClick(FileItem item);
    }

    private final List<FileItem> items = new ArrayList<>();
    private OnFileClickListener listener;

    public void setOnFileClickListener(OnFileClickListener listener) {
        this.listener = listener;
    }

    public void setData(List<FileItem> data) {
        items.clear();
        if (data != null) items.addAll(data);
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public ViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        View view = LayoutInflater.from(parent.getContext())
                .inflate(R.layout.item_file_list, parent, false);
        return new ViewHolder(view);
    }

    @Override
    public void onBindViewHolder(@NonNull ViewHolder holder, int position) {
        FileItem item = items.get(position);
        holder.fileName.setText(item.name);
        String description = item.description != null ? item.description.trim() : "";
        if (!description.isEmpty()) {
            holder.fileDetail.setText(description);
        } else {
            holder.fileDetail.setText(formatSize(item.size) + "  •  " +
                    (item.modifiedAt != null ? item.modifiedAt.substring(0, Math.min(10, item.modifiedAt.length())) : ""));
        }
        holder.fileCategory.setText(item.category != null ? item.category : "其他");
        holder.fileIcon.setImageResource(getCategoryIcon(item.category));

        // Set category-specific icon color and background tint
        int accentColor = getCategoryColor(item.category);
        holder.fileIcon.setColorFilter(accentColor);

        // Tint the icon background circle
        if (holder.iconBg.getBackground() instanceof GradientDrawable) {
            GradientDrawable bg = (GradientDrawable) holder.iconBg.getBackground().mutate();
            bg.setColor((accentColor & 0x00FFFFFF) | 0x22000000); // 13% alpha
            bg.setStroke(1, (accentColor & 0x00FFFFFF) | 0x33000000); // 20% alpha border
        }

        holder.itemView.setOnClickListener(v -> {
            if (listener != null) listener.onFileClick(item);
        });
    }

    @Override
    public int getItemCount() {
        return items.size();
    }

    private static String formatSize(long bytes) {
        if (bytes < 1024) return bytes + " B";
        int exp = (int) (Math.log(bytes) / Math.log(1024));
        String pre = "KMGTPE".charAt(exp - 1) + "";
        return String.format("%.1f %sB", bytes / Math.pow(1024, exp), pre);
    }

    private static int getCategoryColor(String category) {
        if (category == null) return 0xFF76B8FF;
        switch (category) {
            case "文档": return 0xFF76B8FF;
            case "图片": return 0xFFA2ABFF;
            case "表格": return 0xFF18A566;
            case "代码文件": return 0xFFF59E0B;
            case "音频": return 0xFF5AB6E6;
            case "视频": return 0xFFE5484D;
            case "压缩包": return 0xFF8B5CF6;
            default: return 0xFF6B7A8E;
        }
    }

    private static int getCategoryIcon(String category) {
        if (category == null) return R.drawable.ic_folder_open;
        switch (category) {
            case "文档": return R.drawable.ic_view_list;
            case "图片": return R.drawable.ic_add_photo;
            case "表格": return R.drawable.ic_analytics;
            case "代码文件": return R.drawable.ic_action;
            case "音频": return R.drawable.ic_mic;
            case "视频": return R.drawable.ic_play;
            case "压缩包": return R.drawable.ic_view_list;
            default: return R.drawable.ic_folder_open;
        }
    }

    static class ViewHolder extends RecyclerView.ViewHolder {
        final TextView fileName;
        final TextView fileDetail;
        final TextView fileCategory;
        final ImageView fileIcon;
        final View iconBg;

        ViewHolder(View itemView) {
            super(itemView);
            fileName = itemView.findViewById(R.id.fileName);
            fileDetail = itemView.findViewById(R.id.fileDetail);
            fileCategory = itemView.findViewById(R.id.fileCategory);
            fileIcon = itemView.findViewById(R.id.fileIcon);
            iconBg = itemView.findViewById(R.id.iconBg);
        }
    }
}
