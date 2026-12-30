package com.example.ai_receiver.ui.schedule;

import android.app.AlertDialog;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.navigation.Navigation;

import com.example.ai_receiver.R;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.api.ApiService;
import com.example.ai_receiver.network.NetworkError;
import com.google.android.material.button.MaterialButton;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/**
 * Schedule board for the phone: today / upcoming / missed, plus the last wake
 * result per item. The old "focus" timer survives as a per-row action.
 */
public class ScheduleListFragment extends Fragment {

    private ApiService api;
    private LinearLayout container;
    private TextView emptyHint;
    private View reloadSchedule;
    private ProgressBar progress;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup group, @Nullable Bundle state) {
        View view = inflater.inflate(R.layout.fragment_schedule_list, group, false);
        container = view.findViewById(R.id.scheduleContainer);
        emptyHint = view.findViewById(R.id.emptyHint);
        reloadSchedule = view.findViewById(R.id.reloadSchedule);
        reloadSchedule.setOnClickListener(v -> load());
        progress = view.findViewById(R.id.progressSchedule);
        api = ApiClient.getApiService(requireContext());
        return view;
    }

    @Override
    public void onResume() {
        super.onResume();
        load();
    }

    private void load() {
        progress.setVisibility(View.VISIBLE);
        emptyHint.setVisibility(View.GONE);
        reloadSchedule.setVisibility(View.GONE);
        api.getScheduleOverview().enqueue(new Callback<Map<String, Object>>() {
            @Override
            public void onResponse(Call<Map<String, Object>> call, Response<Map<String, Object>> response) {
                mainHandler.post(() -> {
                    if (getView() == null) return;
                    progress.setVisibility(View.GONE);
                    if (!response.isSuccessful() || response.body() == null) {
                        showLoadError();
                        Toast.makeText(getContext(), NetworkError.fromResponse(response), Toast.LENGTH_SHORT).show();
                        return;
                    }
                    Map<String, Object> data = asMap(response.body().get("data"));
                    render(data);
                });
            }

            @Override
            public void onFailure(Call<Map<String, Object>> call, Throwable t) {
                mainHandler.post(() -> {
                    if (getView() == null) return;
                    progress.setVisibility(View.GONE);
                    showLoadError();
                    Toast.makeText(getContext(), NetworkError.fromThrowable(t), Toast.LENGTH_SHORT).show();
                });
            }
        });
    }

    private void showLoadError() {
        container.removeAllViews();
        reloadSchedule.setVisibility(View.VISIBLE);
    }

    private void render(Map<String, Object> data) {
        container.removeAllViews();
        int shown = 0;
        shown += renderSection("已过期", asList(data.get("overdue")), true, R.color.ai_error);
        shown += renderSection("今天", asList(data.get("today")), false, R.color.gold_ink);
        shown += renderSection("未来", asList(data.get("upcoming")), true, R.color.gold_ink);
        emptyHint.setVisibility(shown == 0 ? View.VISIBLE : View.GONE);
    }

    private int renderSection(String title, List<Map<String, Object>> items, boolean showDate, int titleColor) {
        if (items.isEmpty()) {
            return 0;
        }
        TextView header = new TextView(requireContext());
        header.setText(title + "  ·  " + items.size());
        header.setTextColor(requireContext().getColor(titleColor));
        header.setTextSize(14f);
        header.setPadding(dp(4), dp(12), 0, dp(6));
        container.addView(header);
        for (Map<String, Object> item : items) {
            container.addView(buildRow(item, showDate));
        }
        return items.size();
    }

    private View buildRow(Map<String, Object> item, boolean showDate) {
        View row = LayoutInflater.from(requireContext()).inflate(R.layout.item_schedule_row, container, false);
        String id = str(item.get("id"));
        String date = str(item.get("date"));
        String affair = str(item.get("affairs"));
        String status = str(item.get("status"));
        boolean wake = bool(item.get("is_wake"));
        String why = str(item.get("wake_why"));

        TextView time = row.findViewById(R.id.tvRowTime);
        time.setText(shortTime(date, showDate));

        ((TextView) row.findViewById(R.id.tvRowAffair)).setText(affair.isEmpty() ? "（无事项）" : affair);

        TextView statusView = row.findViewById(R.id.tvRowStatus);
        statusView.setText(statusLabel(status));
        statusView.setTextColor(requireContext().getColor(statusColor(status)));

        StringBuilder meta = new StringBuilder();
        if (wake) {
            meta.append("计划唤醒");
        }
        if (!why.isEmpty()) {
            if (meta.length() > 0) meta.append(" · ");
            meta.append(why);
        }
        TextView metaView = row.findViewById(R.id.tvRowMeta);
        if (meta.length() == 0) {
            metaView.setVisibility(View.GONE);
        } else {
            metaView.setText(meta);
        }

        Map<String, Object> lastWake = asMap(item.get("last_wake"));
        TextView lastWakeView = row.findViewById(R.id.tvRowLastWake);
        if (!lastWake.isEmpty()) {
            String outcome = str(lastWake.get("outcome"));
            String message = str(lastWake.get("message"));
            String at = str(lastWake.get("at"));
            String head = "上次唤醒 " + (at.length() >= 16 ? at.substring(5, 16).replace('T', ' ') : at);
            if (!outcome.isEmpty()) head += " · " + outcomeLabel(outcome);
            lastWakeView.setText(message.isEmpty() ? head : head + "\n" + message);
            lastWakeView.setVisibility(View.VISIBLE);
        }

        MaterialButton timer = row.findViewById(R.id.btnTimer);
        MaterialButton done = row.findViewById(R.id.btnDone);
        MaterialButton cancel = row.findViewById(R.id.btnCancel);
        MaterialButton retry = row.findViewById(R.id.btnRetry);

        boolean actionable = "pending".equals(status) || "running".equals(status);
        done.setVisibility(actionable ? View.VISIBLE : View.GONE);
        cancel.setVisibility(actionable ? View.VISIBLE : View.GONE);
        retry.setVisibility("failed".equals(status) ? View.VISIBLE : View.GONE);

        timer.setOnClickListener(v -> openTimer(id, affair));
        done.setOnClickListener(v -> confirm("标记完成", affair, () -> action(api.completeSchedule(id))));
        cancel.setOnClickListener(v -> confirm("取消日程", affair, () -> action(api.cancelSchedule(id))));
        retry.setOnClickListener(v -> action(api.retrySchedule(id)));
        return row;
    }

    private void openTimer(String scheduleId, String affair) {
        Bundle args = new Bundle();
        args.putString("schedule_id", scheduleId == null ? "" : scheduleId);
        args.putString("track_data", affair == null ? "" : affair);
        Navigation.findNavController(requireView()).navigate(R.id.nav_schedule_tracker, args);
    }

    private void confirm(String title, String affair, Runnable onConfirm) {
        new AlertDialog.Builder(requireContext())
                .setTitle(title)
                .setMessage(affair == null || affair.isEmpty() ? "确定吗？" : "「" + affair + "」")
                .setPositiveButton("确定", (dialog, which) -> onConfirm.run())
                .setNegativeButton("再想想", null)
                .show();
    }

    private void action(Call<Map<String, Object>> call) {
        call.enqueue(new Callback<Map<String, Object>>() {
            @Override
            public void onResponse(Call<Map<String, Object>> c, Response<Map<String, Object>> response) {
                mainHandler.post(() -> {
                    if (!response.isSuccessful()) {
                        Toast.makeText(getContext(), NetworkError.fromResponse(response), Toast.LENGTH_SHORT).show();
                    }
                    load();
                });
            }

            @Override
            public void onFailure(Call<Map<String, Object>> c, Throwable t) {
                mainHandler.post(() -> Toast.makeText(getContext(), NetworkError.fromThrowable(t), Toast.LENGTH_SHORT).show());
            }
        });
    }

    private String shortTime(String date, boolean showDate) {
        if (date.length() < 16) {
            return date;
        }
        String clock = date.substring(11, 16);
        return showDate ? date.substring(5, 10) + " " + clock : clock;
    }

    private String statusLabel(String status) {
        switch (status) {
            case "running": return "执行中";
            case "failed": return "失败";
            case "completed": return "已完成";
            case "cancelled": return "已取消";
            case "expired": return "已过期";
            default: return "待触发";
        }
    }

    private int statusColor(String status) {
        switch (status) {
            case "failed": return R.color.ai_error;
            case "completed": return R.color.ai_success;
            case "running": return R.color.ai_warning;
            case "cancelled":
            case "expired": return R.color.ai_muted;
            default: return R.color.ai_primary;
        }
    }

    private String outcomeLabel(String outcome) {
        switch (outcome) {
            case "done": return "完成";
            case "nothing_changed": return "无变化";
            case "blocked": return "受阻";
            default: return outcome;
        }
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }

    private static String str(Object value) {
        return value == null ? "" : String.valueOf(value).trim();
    }

    private static boolean bool(Object value) {
        if (value instanceof Boolean) return (Boolean) value;
        return "true".equalsIgnoreCase(String.valueOf(value));
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> asMap(Object value) {
        if (value instanceof Map) return (Map<String, Object>) value;
        return Collections.emptyMap();
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> asList(Object value) {
        if (!(value instanceof List)) return Collections.emptyList();
        List<Map<String, Object>> items = new ArrayList<>();
        for (Object entry : (List<Object>) value) {
            if (entry instanceof Map) items.add((Map<String, Object>) entry);
        }
        return items;
    }
}
