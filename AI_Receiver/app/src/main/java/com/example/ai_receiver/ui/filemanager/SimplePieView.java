package com.example.ai_receiver.ui.filemanager;

import android.content.Context;
import android.graphics.BlurMaskFilter;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.util.AttributeSet;
import android.view.View;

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
            0xFF2F78E8, // deep blue
            0xFF5AB6E6, // cyan
            0xFFA2ABFF, // lavender
            0xFF18A566, // green
            0xFFF59E0B, // amber
            0xFFE5484D, // coral
            0xFF76B8FF, // tech blue
            0xFF8B5CF6, // purple
    };

    private static final int[] GLOW_COLORS = {
            0x222F78E8,
            0x225AB6E6,
            0x22A2ABFF,
            0x2218A566,
            0x22F59E0B,
            0x22E5484D,
            0x2276B8FF,
            0x228B5CF6,
    };

    private final List<PieEntry> entries = new ArrayList<>();
    private int totalValue = 0;

    private final Paint arcPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint glowPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint bgRingPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint centerPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint centerBorderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint labelPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint tickPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF arcOval = new RectF();
    private final RectF glowOval = new RectF();

    private static final float GAP_DEGREES = 2.5f;
    private static final float RING_WIDTH_RATIO = 0.17f;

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
        setLayerType(LAYER_TYPE_SOFTWARE, null);

        arcPaint.setStyle(Paint.Style.STROKE);
        arcPaint.setStrokeCap(Paint.Cap.ROUND);

        glowPaint.setStyle(Paint.Style.STROKE);
        glowPaint.setStrokeCap(Paint.Cap.ROUND);

        bgRingPaint.setStyle(Paint.Style.STROKE);
        bgRingPaint.setColor(0x0D769CCE);

        centerPaint.setStyle(Paint.Style.FILL);
        centerPaint.setColor(0xFFFAFCFF); // light center

        centerBorderPaint.setStyle(Paint.Style.STROKE);
        centerBorderPaint.setColor(0x2276B8FF);
        centerBorderPaint.setStrokeWidth(1.5f);

        textPaint.setColor(0xFF0B1220); // dark text on light bg
        textPaint.setTextAlign(Paint.Align.CENTER);
        textPaint.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));

        labelPaint.setColor(0xFF6B7A8E); // muted
        labelPaint.setTextAlign(Paint.Align.CENTER);
        labelPaint.setTypeface(Typeface.create("sans-serif-light", Typeface.NORMAL));

        tickPaint.setStyle(Paint.Style.STROKE);
        tickPaint.setColor(0x15769CCE);
        tickPaint.setStrokeWidth(0.5f);
    }

    public void setData(List<PieEntry> data) {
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
        if (entries.isEmpty() || totalValue == 0) return;

        int w = getWidth();
        int h = getHeight();
        float size = Math.min(w, h);
        float cx = w / 2f;
        float cy = h / 2f;

        float ringWidth = size * RING_WIDTH_RATIO;
        float outerRadius = size * 0.42f;
        float midRadius = outerRadius - ringWidth / 2f;

        arcPaint.setStrokeWidth(ringWidth);
        glowPaint.setStrokeWidth(ringWidth + dp(6));
        bgRingPaint.setStrokeWidth(ringWidth + dp(2));

        arcOval.set(cx - midRadius, cy - midRadius, cx + midRadius, cy + midRadius);
        glowOval.set(cx - midRadius, cy - midRadius, cx + midRadius, cy + midRadius);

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
        float totalGap = entries.size() * GAP_DEGREES;
        float availableDegrees = 360f - totalGap;

        // Draw glow layer (soft shadow behind arcs)
        float startAngle = -90f;
        for (int i = 0; i < entries.size(); i++) {
            float sweep = availableDegrees * entries.get(i).value / totalValue;
            glowPaint.setColor(GLOW_COLORS[i % GLOW_COLORS.length]);
            glowPaint.setMaskFilter(new BlurMaskFilter(dp(6), BlurMaskFilter.Blur.NORMAL));
            canvas.drawArc(glowOval, startAngle, sweep, false, glowPaint);
            startAngle += sweep + GAP_DEGREES;
        }

        // Draw main arcs
        startAngle = -90f;
        for (int i = 0; i < entries.size(); i++) {
            float sweep = availableDegrees * entries.get(i).value / totalValue;
            arcPaint.setColor(COLORS[i % COLORS.length]);
            canvas.drawArc(arcOval, startAngle, sweep, false, arcPaint);
            startAngle += sweep + GAP_DEGREES;
        }

        // Center filled circle (light core)
        float innerRadius = midRadius - ringWidth / 2f - dp(3);
        canvas.drawCircle(cx, cy, innerRadius, centerPaint);
        canvas.drawCircle(cx, cy, innerRadius, centerBorderPaint);

        // Center text: total count
        textPaint.setTextSize(innerRadius * 0.50f);
        float textY = cy - (textPaint.descent() + textPaint.ascent()) / 2f - innerRadius * 0.08f;
        canvas.drawText(String.valueOf(totalValue), cx, textY, textPaint);

        // Sub-label
        labelPaint.setTextSize(innerRadius * 0.22f);
        float labelY = textY + textPaint.getTextSize() * 0.45f + labelPaint.getTextSize() * 1.2f;
        canvas.drawText("文件总数", cx, labelY, labelPaint);
    }

    private float dp(float value) {
        return value * getResources().getDisplayMetrics().density;
    }
}
