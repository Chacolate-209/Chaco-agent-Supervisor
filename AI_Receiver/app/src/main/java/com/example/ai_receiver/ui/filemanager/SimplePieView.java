package com.example.ai_receiver.ui.filemanager;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.util.AttributeSet;
import android.view.View;

import com.example.ai_receiver.R;

import java.util.ArrayList;
import java.util.List;

public class SimplePieView extends View {

    public static class PieEntry {
        public final String label;
        public final int value;

        public PieEntry(String label, int value) {
            this.label = label;
            this.value = value;
        }
    }

    private static final int[] COLORS = {
            R.color.tl_c0, R.color.tl_c2, R.color.tl_c1, R.color.tl_c7,
            R.color.tl_c4, R.color.tl_c3, R.color.tl_c5, R.color.tl_c6
    };

    int colorAt(int index) {
        return getContext().getColor(COLORS[index % COLORS.length]);
    }

    private boolean hasData;

    private final List<PieEntry> entries = new ArrayList<>();
    private int totalValue = 0;

    private final Paint arcPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint bgRingPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint centerPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint centerBorderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint labelPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint tickPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF arcOval = new RectF();

    private static final float GAP_DEGREES = 2.5f;
    private static final float RING_WIDTH_RATIO = 0.095f;

    public SimplePieView(Context context) {
        super(context);
        init();
    }

    public SimplePieView(Context context, AttributeSet attrs) {
        super(context, attrs);
        init();
    }

    public SimplePieView(Context context, AttributeSet attrs, int defStyleAttr) {
        super(context, attrs, defStyleAttr);
        init();
    }

    private void init() {

        arcPaint.setStyle(Paint.Style.STROKE);
        arcPaint.setStrokeCap(Paint.Cap.BUTT);

        bgRingPaint.setStyle(Paint.Style.STROKE);
        bgRingPaint.setColor(getContext().getColor(R.color.ai_outline_soft));

        centerPaint.setStyle(Paint.Style.FILL);
        centerPaint.setColor(getContext().getColor(R.color.ai_surface_elevated));

        centerBorderPaint.setStyle(Paint.Style.STROKE);
        centerBorderPaint.setColor(getContext().getColor(R.color.gold_edge));
        centerBorderPaint.setStrokeWidth(dp(1));

        textPaint.setColor(getContext().getColor(R.color.ai_on_surface));
        textPaint.setTextAlign(Paint.Align.CENTER);
        textPaint.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));

        labelPaint.setColor(getContext().getColor(R.color.ai_muted));
        labelPaint.setTextAlign(Paint.Align.CENTER);
        labelPaint.setTypeface(Typeface.create("sans-serif", Typeface.NORMAL));

        tickPaint.setStyle(Paint.Style.STROKE);
        tickPaint.setColor(getContext().getColor(R.color.gold));
        tickPaint.setStrokeWidth(dp(1));
    }

    public void setData(List<PieEntry> data) {
        hasData = data != null;
        entries.clear();
        totalValue = 0;
        if (data != null) {
            entries.addAll(data);
            for (PieEntry e : data) {
                totalValue += e.value;
            }
        }
        invalidate();
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);

        int w = getWidth();
        int h = getHeight();
        float size = Math.min(w, h);
        float cx = w / 2f;
        float cy = h / 2f;

        float ringWidth = size * RING_WIDTH_RATIO;
        float outerRadius = size * 0.42f;
        float midRadius = outerRadius - ringWidth / 2f;

        arcPaint.setStrokeWidth(ringWidth);
        bgRingPaint.setStrokeWidth(ringWidth + dp(2));

        arcOval.set(cx - midRadius, cy - midRadius, cx + midRadius, cy + midRadius);

        // Background ring (very subtle)
        canvas.drawArc(arcOval, 0, 360, false, bgRingPaint);

        // Outer decorative tick marks
        float tickRadius = outerRadius + dp(4);
        for (int i = 0; i < 72; i++) {
            float angle = (float) Math.toRadians(i * 5);
            float x1 = cx + tickRadius * (float) Math.cos(angle);
            float y1 = cy + tickRadius * (float) Math.sin(angle);
            float x2 = cx + (tickRadius + dp(2.5f)) * (float) Math.cos(angle);
            float y2 = cy + (tickRadius + dp(2.5f)) * (float) Math.sin(angle);
            canvas.drawLine(x1, y1, x2, y2, tickPaint);
        }

        // Calculate available degrees after gaps
        float totalGap = entries.size() > 1 ? entries.size() * GAP_DEGREES : 0;
        float availableDegrees = 360f - totalGap;

        float startAngle = -90f;
        for (int i = 0; totalValue > 0 && i < entries.size(); i++) {
            float sweep = availableDegrees * entries.get(i).value / totalValue;
            arcPaint.setColor(colorAt(i));
            canvas.drawArc(arcOval, startAngle, sweep, false, arcPaint);
            startAngle += sweep + GAP_DEGREES;
        }

        // Center filled circle (light core)
        float innerRadius = midRadius - ringWidth / 2f - dp(3);
        canvas.drawCircle(cx, cy, innerRadius, centerPaint);
        canvas.drawCircle(cx, cy, innerRadius, centerBorderPaint);

        // Center text: total count
        textPaint.setTextSize(innerRadius * 0.50f);
        float width = textPaint.measureText(String.valueOf(totalValue));
        if (width > innerRadius * 1.7f) {
            textPaint.setTextSize(textPaint.getTextSize() * innerRadius * 1.7f / width);
        }
        float textY = cy - (textPaint.descent() + textPaint.ascent()) / 2f - innerRadius * 0.08f;
        canvas.drawText(hasData ? String.valueOf(totalValue) : "—", cx, textY, textPaint);

        // Sub-label
        labelPaint.setTextSize(innerRadius * 0.22f);
        float labelY = textY + textPaint.getTextSize() * 0.45f + labelPaint.getTextSize() * 1.2f;
        canvas.drawText("文件总数", cx, labelY, labelPaint);
    }

    private float dp(float value) {
        return value * getResources().getDisplayMetrics().density;
    }
}
