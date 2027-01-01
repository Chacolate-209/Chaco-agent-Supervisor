package com.example.ai_receiver.ui.timeline;

import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.app.Dialog;
import android.app.TimePickerDialog;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.view.Gravity;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.navigation.Navigation;
import com.example.ai_receiver.R;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.api.ApiService;
import com.example.ai_receiver.network.NetworkError;
import com.google.android.material.button.MaterialButton;
import com.google.android.material.floatingactionbutton.FloatingActionButton;

import com.google.gson.JsonObject;
import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Response;

/**
 * Day timeline: axis + colored segments; list shows {@code text_preview} only.
 * FAB → lightweight quick note. Long-press range → create node.
 */
public class TimelineFragment extends Fragment implements DayTimelineView.Listener {

    private DayTimelineView dayTimeline;
    private TextView tvDayTitle;
    private TextView tvDaySub;
    private TextView tvEmpty;
    private ProgressBar progress;
    private FloatingActionButton fabQuickNote;
    private LinearLayout weekStrip;

    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final Calendar day = Calendar.getInstance();
    private final List<TimelineNode> nodes = new ArrayList<>();
    private final Map<String, Integer> badgeCounts = new HashMap<>();
    @Nullable
    private Call<ResponseBody> activeCall;
    private int selectedColor = 0;

    private static final int[] COLOR_RES = {
            R.color.tl_c0, R.color.tl_c1, R.color.tl_c2, R.color.tl_c3,
            R.color.tl_c4, R.color.tl_c5, R.color.tl_c6, R.color.tl_c7
    };

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container,
                             @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.fragment_timeline, container, false);

        dayTimeline = view.findViewById(R.id.dayTimeline);
        tvDayTitle = view.findViewById(R.id.tvDayTitle);
        tvDaySub = view.findViewById(R.id.tvDaySub);
        tvEmpty = view.findViewById(R.id.tvEmpty);
        progress = view.findViewById(R.id.progressTimeline);
        fabQuickNote = view.findViewById(R.id.fabQuickNote);
        weekStrip = view.findViewById(R.id.weekStrip);

        ImageButton btnPrev = view.findViewById(R.id.btnPrevDay);
        ImageButton btnNext = view.findViewById(R.id.btnNextDay);
        MaterialButton btnToday = view.findViewById(R.id.btnToday);

        dayTimeline.setListener(this);
        btnPrev.setOnClickListener(v -> shiftDay(-1));
        btnNext.setOnClickListener(v -> shiftDay(1));
        btnToday.setOnClickListener(v -> {
            day.setTimeInMillis(System.currentTimeMillis());
            refreshHeader();
            loadDay(true);
        });
        fabQuickNote.setOnClickListener(v -> showQuickActions());

        refreshHeader();
        renderWeekStrip();
        return view;
    }

    @Override
    public void onResume() {
        super.onResume();
        loadDay(false);
    }

    @Override
    public void onDestroyView() {
        if (activeCall != null) activeCall.cancel();
        super.onDestroyView();
    }

    @Override
    public void onDestroy() {
        io.shutdownNow();
        super.onDestroy();
    }

    private void showQuickActions() {
        PopupMenu popup = new PopupMenu(requireContext(), fabQuickNote);
        popup.getMenu().add(0, 1, 0, "速记（文字）");
        popup.getMenu().add(0, 2, 1, "上传图片 / 截图");
        popup.getMenu().add(0, 3, 2, "新建日程");
        popup.setOnMenuItemClickListener(item -> {
            if (item.getItemId() == 1) {
                openQuickNote();
                return true;
            }
            if (item.getItemId() == 2) {
                Navigation.findNavController(requireView()).navigate(R.id.nav_quick_note);
                return true;
            }
            if (item.getItemId() == 3) {
                openNewSchedule();
                return true;
            }
            return false;
        });
        popup.show();
    }

    private void openQuickNote() {
        // Compact dialog for "now" segment; full quick-note page remains at nav_quick_note
        Calendar now = Calendar.getInstance();
        int start = now.get(Calendar.HOUR_OF_DAY) * 60 + Math.max(0, now.get(Calendar.MINUTE) - 10);
        int end = Math.min(24 * 60, start + 30);
        showNodeDialog(null, start, end, true);
    }

    private void openNewSchedule() {
        EditText input = new EditText(requireContext());
        input.setHint("日程事项，例如：交周报");
        input.setSingleLine(false);
        input.setMinLines(1);
        input.setMaxLines(3);
        int pad = Math.round(20 * getResources().getDisplayMetrics().density);
        input.setPadding(pad, pad / 2, pad, pad / 2);
        new AlertDialog.Builder(requireContext())
            .setTitle("新建日程")
            .setView(input)
            .setPositiveButton("下一步", (dialog, which) -> {
                String affair = input.getText() == null ? "" : input.getText().toString().trim();
                if (affair.isEmpty()) {
                    Toast.makeText(requireContext(), "先写事项", Toast.LENGTH_SHORT).show();
                    return;
                }
                pickScheduleTime(affair);
            })
            .setNegativeButton("取消", null)
            .show();
    }

    private void pickScheduleTime(String affair) {
        Calendar initial = (Calendar) day.clone();
        DatePickerDialog dateDialog = new DatePickerDialog(
            requireContext(),
            (view, year, month, dayOfMonth) -> {
                Calendar picked = Calendar.getInstance();
                picked.set(year, month, dayOfMonth, 9, 0, 0);
                picked.set(Calendar.MILLISECOND, 0);
                new TimePickerDialog(
                    requireContext(),
                    (timeView, hourOfDay, minute) -> {
                        Calendar target = (Calendar) picked.clone();
                        target.set(Calendar.HOUR_OF_DAY, hourOfDay);
                        target.set(Calendar.MINUTE, minute);
                        createSchedule(affair, target);
                    },
                    9, 0, true
                ).show();
            },
            initial.get(Calendar.YEAR),
            initial.get(Calendar.MONTH),
            initial.get(Calendar.DAY_OF_MONTH)
        );
        dateDialog.show();
    }

    private void createSchedule(String affair, Calendar target) {
        String dateText = new SimpleDateFormat("yyyy-MM-dd HH:mm:00", Locale.US).format(target.getTime());
        JsonObject body = new JsonObject();
        body.addProperty("affairs", affair);
        body.addProperty("text", affair);
        body.addProperty("date", dateText);
        body.addProperty("kind", "schedule");
        body.addProperty("action", "reminder");
        body.addProperty("source", "mobile_timeline");
        ApiService api = ApiClient.getApiService(requireContext());
        api.saveSchedule(body).enqueue(new retrofit2.Callback<JsonObject>() {
            @Override
            public void onResponse(retrofit2.Call<JsonObject> call, retrofit2.Response<JsonObject> response) {
                if (!isAdded()) return;
                if (!response.isSuccessful() || response.body() == null) {
                    Toast.makeText(requireContext(), "日程创建失败", Toast.LENGTH_SHORT).show();
                    return;
                }
                Toast.makeText(requireContext(), "日程已创建，并写入当天时间线", Toast.LENGTH_SHORT).show();
                day.setTime(target.getTime());
                refreshHeader();
                loadDay(true);
            }

            @Override
            public void onFailure(retrofit2.Call<JsonObject> call, Throwable t) {
                if (isAdded()) {
                    Toast.makeText(requireContext(), "日程创建失败：" + (t.getMessage() == null ? "网络错误" : t.getMessage()), Toast.LENGTH_SHORT).show();
                }
            }
        });
    }

    private void shiftDay(int delta) {
        day.add(Calendar.DAY_OF_MONTH, delta);
        refreshHeader();
        loadDay(true);
    }

    private void refreshHeader() {
        String iso = dayIso();
        boolean today = iso.equals(todayIso());
        tvDayTitle.setText(today ? "今天" : formatTitle(day));
        tvDaySub.setText(iso + " · " + nodes.size() + " 段");
        dayTimeline.setFocusDate(iso);
        renderWeekStrip();
    }

    private static String formatTitle(Calendar c) {
        return new SimpleDateFormat("M月d日 EEE", Locale.CHINA).format(c.getTime());
    }

    private String dayIso() {
        return new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(day.getTime());
    }

    private static String todayIso() {
        return new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(new java.util.Date());
    }

    private static String hm(int minutes) {
        minutes = Math.max(0, Math.min(24 * 60 - 1, minutes));
        return String.format(Locale.US, "%02d:%02d", minutes / 60, minutes % 60);
    }

    private void setLoading(boolean loading) {
        if (progress != null) progress.setVisibility(loading ? View.VISIBLE : View.GONE);
    }

    private void loadDay(boolean scrollNow) {
        if (!isAdded()) return;
        setLoading(true);
        final String date = dayIso();
        io.execute(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Call<ResponseBody> call = api.getLifeTimeline(date, null, null, null);
                activeCall = call;
                Response<ResponseBody> resp = call.execute();
                if (!resp.isSuccessful() || resp.body() == null) {
                    showLoadFailure(date, NetworkError.fromResponse(resp));
                    return;
                }
                List<TimelineNode> parsed = parseNodes(resp.body().string(), date);
                postUi(() -> {
                    setLoading(false);
                    activeCall = null;
                    if (!date.equals(dayIso())) return;
                    nodes.clear();
                    nodes.addAll(parsed);
                    dayTimeline.setNodes(nodes);
                    tvDaySub.setText(date + " · " + nodes.size() + " 段");
                    loadBadges();
                    if (tvEmpty != null) {
                        tvEmpty.setText("这天还没有片段");
                        tvEmpty.setOnClickListener(null);
                        tvEmpty.setClickable(false);
                        tvEmpty.setVisibility(nodes.isEmpty() ? View.VISIBLE : View.GONE);
                    }
                    if (scrollNow || dayIso().equals(todayIso())) {
                        Calendar now = Calendar.getInstance();
                        int m = now.get(Calendar.HOUR_OF_DAY) * 60 + now.get(Calendar.MINUTE);
                        dayTimeline.scrollToMinutes(Math.max(0, m - 90));
                    }
                });
            } catch (Exception e) {
                showLoadFailure(date, e instanceof org.json.JSONException
                        ? "主机返回的时间轴格式不正确" : NetworkError.fromThrowable(e));
            }
        });
    }

    private void showLoadFailure(String date, String message) {
        postUi(() -> {
            if (!date.equals(dayIso())) return;
            setLoading(false);
            activeCall = null;
            nodes.clear();
            dayTimeline.setNodes(nodes);
            tvDaySub.setText(date);
            tvEmpty.setText(message + "\n点击重试");
            tvEmpty.setOnClickListener(v -> loadDay(false));
            tvEmpty.setVisibility(View.VISIBLE);
        });
    }

    private List<TimelineNode> parseNodes(String json, String fallbackDay) throws org.json.JSONException {
        List<TimelineNode> list = new ArrayList<>();
        JSONObject obj = new JSONObject(json == null ? "{}" : json);
        if (!obj.optBoolean("ok", false)) throw new org.json.JSONException("ok");
        JSONArray arr = obj.getJSONArray("nodes");
        for (int i = 0; i < arr.length(); i++) {
            JSONObject n = arr.optJSONObject(i);
            if (n == null) continue;
            TimelineNode node = new TimelineNode();
            node.id = n.optString("id", "");
            node.eventDate = n.optString("event_date", fallbackDay);
            node.timeStart = n.optString("time_start", "12:00");
            node.timeEnd = n.optString("time_end", "12:30");
            node.startMinutes = n.optInt("start_minutes", parseHm(node.timeStart));
            node.endMinutes = n.optInt("end_minutes", parseHm(node.timeEnd));
            node.kind = n.optString("kind", "");
            node.scheduleId = n.optString("schedule_id", "");
            node.scheduleStatus = n.optString("schedule_status", "");
            node.affairs = n.optString("affairs", "");
            node.textPreview = n.optString("text_preview", "");
            if (n.has("text") && !n.isNull("text")) {
                node.text = n.optString("text", null);
            }
            node.colorIndex = n.optInt("color_index", 0);
            node.mediaCount = n.optInt("media_count", 0);
            if (node.id.isEmpty()) continue;
            list.add(node);
        }
        return list;
    }

    private static int parseHm(String hm) {
        try {
            String[] p = hm.split(":");
            return Integer.parseInt(p[0]) * 60 + Integer.parseInt(p[1]);
        } catch (Exception e) {
            return 12 * 60;
        }
    }

    @Override
    public void onNodeClick(@NonNull TimelineNode node) {
        // Fetch full text for edit (list API omits text)
        setLoading(true);
        io.execute(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Response<ResponseBody> resp = api.getLifeTimelineNode(node.id, node.eventDate).execute();
                String body = resp.body() != null ? resp.body().string()
                        : (resp.errorBody() != null ? resp.errorBody().string() : "{}");
                JSONObject obj = new JSONObject(body);
                if (obj.optBoolean("ok", false) && obj.optJSONObject("node") != null) {
                    JSONObject n = obj.getJSONObject("node");
                    node.text = n.optString("text", node.textPreview);
                    node.timeStart = n.optString("time_start", node.timeStart);
                    node.timeEnd = n.optString("time_end", node.timeEnd);
                    node.startMinutes = n.optInt("start_minutes", node.startMinutes);
                    node.endMinutes = n.optInt("end_minutes", node.endMinutes);
                    node.colorIndex = n.optInt("color_index", node.colorIndex);
                    node.kind = n.optString("kind", node.kind);
                    node.scheduleId = n.optString("schedule_id", node.scheduleId);
                    node.scheduleStatus = n.optString("schedule_status", node.scheduleStatus);
                    node.affairs = n.optString("affairs", node.affairs);
                } else if (node.text == null) {
                    node.text = node.textPreview;
                }
            } catch (Exception ignored) {
                if (node.text == null) node.text = node.textPreview;
            }
            postUi(() -> {
                setLoading(false);
                showNodeDialog(node, node.startMinutes, node.endMinutes, false);
            });
        });
    }

    @Override
    public void onCreateRange(int startMinutes, int endMinutes) {
        showNodeDialog(null, startMinutes, endMinutes, false);
    }

    @Override
    public void onResizeNode(@NonNull TimelineNode node, int startMinutes, int endMinutes) {
        Map<String, Object> body = new HashMap<>();
        body.put("event_date", node.eventDate != null ? node.eventDate : dayIso());
        body.put("time_start", hm(startMinutes));
        body.put("time_end", hm(endMinutes));
        patchNode(node.id, body, "时段已更新");
    }

    private void showNodeDialog(@Nullable TimelineNode existing, int startMin, int endMin, boolean quick) {
        if (!isAdded()) return;
        Dialog dialog = new Dialog(requireContext());
        View content = LayoutInflater.from(requireContext()).inflate(R.layout.dialog_timeline_node, null);
        dialog.setContentView(content);
        if (dialog.getWindow() != null) {
            dialog.getWindow().setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            dialog.getWindow().setBackgroundDrawableResource(android.R.color.transparent);
            content.setBackgroundResource(R.drawable.bg_panel_round_24);
        }

        TextView title = content.findViewById(R.id.tvDialogTitle);
        EditText etStart = content.findViewById(R.id.etTimeStart);
        EditText etEnd = content.findViewById(R.id.etTimeEnd);
        EditText etText = content.findViewById(R.id.etNodeText);
        LinearLayout colors = content.findViewById(R.id.layoutColors);
        MaterialButton btnDelete = content.findViewById(R.id.btnDeleteNode);
        MaterialButton btnCancelSchedule = content.findViewById(R.id.btnCancelSchedule);
        MaterialButton btnCancel = content.findViewById(R.id.btnCancelNode);
        MaterialButton btnSave = content.findViewById(R.id.btnSaveNode);

        boolean isNew = existing == null;
        boolean planned = existing != null && existing.isPlanned();
        boolean unfilled = existing != null && existing.isUnfilledPlanned();
        if (quick) {
            title.setText("速记 · 当前时段");
        } else if (isNew) {
            title.setText("新建片段");
        } else if (existing.isCancelledPlanned()) {
            title.setText("已取消的预定");
        } else if (planned) {
            title.setText(unfilled ? "预定日程 · 待完善" : "预定日程");
        } else {
            title.setText("编辑片段");
        }
        etStart.setText(hm(startMin));
        etEnd.setText(hm(endMin));
        if (existing != null) {
            String body = existing.text != null ? existing.text : "";
            if (body.isEmpty() && existing.affairs != null) {
                etText.setHint("完善内容：" + existing.affairs);
            }
            etText.setText(body);
            selectedColor = Math.max(0, Math.min(7, existing.colorIndex));
            btnDelete.setVisibility(planned ? View.GONE : View.VISIBLE);
            if (btnCancelSchedule != null) {
                btnCancelSchedule.setVisibility(unfilled ? View.VISIBLE : View.GONE);
            }
        } else {
            etText.setText("");
            selectedColor = (int) (System.currentTimeMillis() % 8);
            btnDelete.setVisibility(View.GONE);
            if (btnCancelSchedule != null) btnCancelSchedule.setVisibility(View.GONE);
        }

        colors.removeAllViews();
        int size = (int) (28 * getResources().getDisplayMetrics().density);
        int margin = (int) (6 * getResources().getDisplayMetrics().density);
        for (int i = 0; i < 8; i++) {
            final int idx = i;
            View swatch = new View(requireContext());
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(size, size);
            lp.setMarginEnd(margin);
            swatch.setLayoutParams(lp);
            GradientDrawable gd = new GradientDrawable();
            gd.setShape(GradientDrawable.OVAL);
            gd.setColor(ContextCompat.getColor(requireContext(), COLOR_RES[i]));
            if (i == selectedColor) {
                gd.setStroke((int) (3 * getResources().getDisplayMetrics().density),
                        ContextCompat.getColor(requireContext(), R.color.ai_on_surface));
            }
            swatch.setBackground(gd);
            swatch.setOnClickListener(v -> {
                selectedColor = idx;
                // refresh borders
                for (int j = 0; j < colors.getChildCount(); j++) {
                    View child = colors.getChildAt(j);
                    GradientDrawable g = new GradientDrawable();
                    g.setShape(GradientDrawable.OVAL);
                    g.setColor(ContextCompat.getColor(requireContext(), COLOR_RES[j]));
                    if (j == selectedColor) {
                        g.setStroke((int) (3 * getResources().getDisplayMetrics().density),
                                ContextCompat.getColor(requireContext(), R.color.ai_on_surface));
                    }
                    child.setBackground(g);
                }
            });
            colors.addView(swatch);
        }

        btnCancel.setOnClickListener(v -> dialog.dismiss());
        if (btnCancelSchedule != null) {
            btnCancelSchedule.setOnClickListener(v -> {
                if (existing == null) return;
                dialog.dismiss();
                cancelScheduleNode(existing);
            });
        }
        btnDelete.setOnClickListener(v -> {
            if (existing == null) return;
            dialog.dismiss();
            deleteNode(existing);
        });
        btnSave.setOnClickListener(v -> {
            String ts = etStart.getText().toString().trim();
            String te = etEnd.getText().toString().trim();
            String text = etText.getText().toString().trim();
            if (!ts.matches("\\d{1,2}:\\d{2}") || !te.matches("\\d{1,2}:\\d{2}")) {
                Toast.makeText(requireContext(), "时间格式 HH:mm", Toast.LENGTH_SHORT).show();
                return;
            }
            dialog.dismiss();
            if (isNew) {
                createNode(ts, te, text, selectedColor, quick);
            } else {
                Map<String, Object> body = new HashMap<>();
                body.put("event_date", existing.eventDate != null ? existing.eventDate : dayIso());
                body.put("time_start", ts);
                body.put("time_end", te);
                body.put("text", text);
                body.put("color_index", selectedColor);
                patchNode(existing.id, body, unfilled ? "已完善预定" : "已保存");
            }
        });

        dialog.show();
        if (quick) {
            etText.requestFocus();
        }
    }

    private void createNode(String timeStart, String timeEnd, String text, int color, boolean quick) {
        setLoading(true);
        io.execute(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Map<String, Object> body = new HashMap<>();
                body.put("event_date", dayIso());
                body.put("time_start", timeStart);
                body.put("time_end", timeEnd);
                body.put("text", text);
                body.put("color_index", color);
                body.put("source", quick ? "mobile_quick" : "mobile_timeline");
                Response<ResponseBody> resp = api.createLifeTimelineNode(body).execute();
                boolean ok = resp.isSuccessful();
                String raw = resp.body() != null ? resp.body().string()
                        : (resp.errorBody() != null ? resp.errorBody().string() : "");
                if (ok) {
                    try {
                        JSONObject o = new JSONObject(raw);
                        ok = o.optBoolean("ok", ok);
                    } catch (Exception ignored) {
                    }
                }
                final boolean success = ok;
                postUi(() -> {
                    setLoading(false);
                    if (success) {
                        Toast.makeText(requireContext(), quick ? "已速记" : "已创建", Toast.LENGTH_SHORT).show();
                        loadDay(false);
                    } else {
                        Toast.makeText(requireContext(), "创建失败", Toast.LENGTH_SHORT).show();
                    }
                });
            } catch (Exception e) {
                postUi(() -> {
                    setLoading(false);
                    Toast.makeText(requireContext(), "网络异常", Toast.LENGTH_SHORT).show();
                });
            }
        });
    }

    private void patchNode(String id, Map<String, Object> body, String okMsg) {
        setLoading(true);
        io.execute(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Response<ResponseBody> resp = api.updateLifeTimelineNode(id, body).execute();
                boolean ok = resp.isSuccessful();
                if (resp.code() == 405 || resp.code() == 501) {
                    // some proxies strip PATCH — fall back to PUT
                    resp = api.updateLifeTimelineNodePut(id, body).execute();
                    ok = resp.isSuccessful();
                }
                String raw = resp.body() != null ? resp.body().string()
                        : (resp.errorBody() != null ? resp.errorBody().string() : "");
                if (ok) {
                    try {
                        ok = new JSONObject(raw).optBoolean("ok", true);
                    } catch (Exception ignored) {
                    }
                }
                final boolean success = ok;
                postUi(() -> {
                    setLoading(false);
                    if (success) {
                        Toast.makeText(requireContext(), okMsg, Toast.LENGTH_SHORT).show();
                        loadDay(false);
                    } else {
                        Toast.makeText(requireContext(), "更新失败", Toast.LENGTH_SHORT).show();
                        loadDay(false);
                    }
                });
            } catch (Exception e) {
                postUi(() -> {
                    setLoading(false);
                    Toast.makeText(requireContext(), "网络异常", Toast.LENGTH_SHORT).show();
                    loadDay(false);
                });
            }
        });
    }

    private void deleteNode(TimelineNode node) {
        setLoading(true);
        io.execute(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Response<ResponseBody> resp = api.deleteLifeTimelineNode(
                        node.id, node.eventDate != null ? node.eventDate : dayIso()).execute();
                boolean ok = resp.isSuccessful();
                postUi(() -> {
                    setLoading(false);
                    Toast.makeText(requireContext(), ok ? "已删除" : "删除失败", Toast.LENGTH_SHORT).show();
                    loadDay(false);
                });
            } catch (Exception e) {
                postUi(() -> {
                    setLoading(false);
                    Toast.makeText(requireContext(), "网络异常", Toast.LENGTH_SHORT).show();
                });
            }
        });
    }

    private void cancelScheduleNode(TimelineNode node) {
        setLoading(true);
        io.execute(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Map<String, Object> body = new HashMap<>();
                body.put("event_date", node.eventDate != null ? node.eventDate : dayIso());
                body.put("cancel_schedule", true);
                Response<ResponseBody> resp = api.updateLifeTimelineNode(node.id, body).execute();
                boolean ok = resp.isSuccessful();
                if (resp.code() == 405 || resp.code() == 501) {
                    resp = api.updateLifeTimelineNodePut(node.id, body).execute();
                    ok = resp.isSuccessful();
                }
                if (ok) {
                    try {
                        ok = new JSONObject(resp.body() != null ? resp.body().string() : "{}").optBoolean("ok", true);
                    } catch (Exception ignored) {
                    }
                }
                final boolean success = ok;
                postUi(() -> {
                    setLoading(false);
                    Toast.makeText(requireContext(), success ? "已取消这个日程" : "取消失败", Toast.LENGTH_SHORT).show();
                    loadDay(false);
                });
            } catch (Exception e) {
                postUi(() -> {
                    setLoading(false);
                    Toast.makeText(requireContext(), "网络异常", Toast.LENGTH_SHORT).show();
                });
            }
        });
    }

    private void loadBadges() {
        io.execute(() -> {
            try {
                Calendar start = (Calendar) day.clone();
                start.add(Calendar.DAY_OF_MONTH, -3);
                Calendar end = (Calendar) day.clone();
                end.add(Calendar.DAY_OF_MONTH, 3);
                SimpleDateFormat fmt = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
                ApiService api = ApiClient.getApiService(requireContext());
                Response<ResponseBody> resp = api.getLifeTimelineBadges(
                        fmt.format(start.getTime()), fmt.format(end.getTime())).execute();
                String raw = resp.body() != null ? resp.body().string() : "{}";
                JSONObject obj = new JSONObject(raw);
                Map<String, Integer> next = new HashMap<>();
                JSONObject badges = obj.optJSONObject("badges");
                if (badges != null) {
                    JSONArray names = badges.names();
                    if (names != null) {
                        for (int i = 0; i < names.length(); i++) {
                            String key = names.optString(i);
                            next.put(key, badges.optInt(key, 0));
                        }
                    }
                }
                postUi(() -> {
                    badgeCounts.clear();
                    badgeCounts.putAll(next);
                    renderWeekStrip();
                });
            } catch (Exception ignored) {
            }
        });
    }

    private void renderWeekStrip() {
        if (weekStrip == null || !isAdded()) return;
        weekStrip.removeAllViews();
        float density = getResources().getDisplayMetrics().density;
        SimpleDateFormat isoFmt = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        SimpleDateFormat dayFmt = new SimpleDateFormat("d", Locale.CHINA);
        SimpleDateFormat weekFmt = new SimpleDateFormat("EEE", Locale.CHINA);
        String selected = dayIso();
        for (int offset = -3; offset <= 3; offset++) {
            Calendar cell = (Calendar) day.clone();
            cell.add(Calendar.DAY_OF_MONTH, offset);
            String iso = isoFmt.format(cell.getTime());
            FrameLayout wrap = new FrameLayout(requireContext());
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
            wrap.setLayoutParams(lp);

            LinearLayout inner = new LinearLayout(requireContext());
            inner.setOrientation(LinearLayout.VERTICAL);
            inner.setGravity(Gravity.CENTER);
            inner.setPadding(0, (int) (4 * density), 0, (int) (8 * density));
            if (iso.equals(selected)) {
                inner.setBackgroundResource(R.drawable.bg_status_pill);
            }

            TextView wd = new TextView(requireContext());
            wd.setText(weekFmt.format(cell.getTime()).replace("星期", "").replace("周", ""));
            wd.setTextSize(12);
            wd.setGravity(Gravity.CENTER);
            wd.setTextColor(ContextCompat.getColor(requireContext(), R.color.ai_muted));

            TextView num = new TextView(requireContext());
            num.setText(dayFmt.format(cell.getTime()));
            num.setTextSize(16);
            num.setGravity(Gravity.CENTER);
            num.setTextColor(ContextCompat.getColor(requireContext(),
                    iso.equals(selected) ? R.color.gold_ink : R.color.ai_on_surface));
            if (iso.equals(selected)) num.setTypeface(null, android.graphics.Typeface.BOLD);

            inner.addView(wd);
            inner.addView(num);
            wrap.addView(inner);

            int badge = badgeCounts.containsKey(iso) ? badgeCounts.get(iso) : 0;
            if (badge > 0) {
                View dot = new View(requireContext());
                int size = (int) (6 * density);
                FrameLayout.LayoutParams dlp = new FrameLayout.LayoutParams(size, size);
                dlp.gravity = Gravity.END | Gravity.TOP;
                dlp.topMargin = (int) (2 * density);
                dlp.rightMargin = (int) (6 * density);
                GradientDrawable gd = new GradientDrawable();
                gd.setShape(GradientDrawable.OVAL);
                gd.setColor(ContextCompat.getColor(requireContext(), R.color.gold));
                dot.setBackground(gd);
                wrap.addView(dot, dlp);
            }
            wrap.setOnClickListener(v -> {
                day.setTimeInMillis(cell.getTimeInMillis());
                refreshHeader();
                loadDay(true);
            });
            weekStrip.addView(wrap);
        }
    }

    private void postUi(Runnable r) {
        if (!isAdded()) return;
        requireActivity().runOnUiThread(() -> {
            if (getView() != null) r.run();
        });
    }
}
