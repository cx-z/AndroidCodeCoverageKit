package platform.coverage.runtime;

import android.app.Activity;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.InsetDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputType;
import android.text.SpannableString;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.StyleSpan;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Native SDK detail form; runtime owns all configuration, files, requests and batch state. */
public final class CoverageConsoleActivity extends Activity {
    private final Handler main = new Handler(Looper.getMainLooper());
    private Button coverageUpload;
    private Button save;
    private Button restore;
    private Button health;
    private Button probe;
    private CoverageRuntime runtime;
    private EditText serverURL;
    private TextView source;
    private TextView summary;
    private TextView result;
    private CoverageConsoleState renderedState;
    private String renderedURL;
    private long renderedRevision = -1;
    private boolean renderedOverride;
    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            render(runtime.consoleState());
            main.postDelayed(this, 500);
        }
    };

    /** Build an independent scroll form with platform widgets and no host resources. */
    @Override public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        runtime = CoverageRuntime.install(getApplication());
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(color(R.color.coverage_console_background));
        // Keep controls inside system bars, including on edge-to-edge Android hosts.
        page.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets.consumeSystemWindowInsets();
        });
        LinearLayout header = new LinearLayout(this);
        header.setGravity(android.view.Gravity.CENTER_VERTICAL);
        Button back = new Button(this);
        back.setText("返回");
        styleButton(back, false);
        back.setOnClickListener(view -> finish());
        header.addView(back);
        TextView title = label("覆盖率网络验证", true);
        title.setGravity(android.view.Gravity.CENTER);
        header.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        View trailingSpace = new View(this);
        trailingSpace.setVisibility(View.INVISIBLE);
        header.addView(trailingSpace, new LinearLayout.LayoutParams(0, 0));
        // Balance the actual back-button width so the title centers on the whole header, including after resizing.
        back.addOnLayoutChangeListener((view, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) -> {
            // Defer until this traversal finishes; laying out the spacer would otherwise clear its request flag.
            trailingSpace.post(() -> {
                int width = back.getWidth();
                if (trailingSpace.getLayoutParams().width != width) {
                    LinearLayout.LayoutParams params = (LinearLayout.LayoutParams)trailingSpace.getLayoutParams();
                    params.width = width;
                    trailingSpace.setLayoutParams(params);
                }
            });
        });
        page.addView(header);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(16), dp(12), dp(16), dp(24));
        scroll.addView(form);
        page.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(page);
        form.addView(label("Coverage Debug 包会自动累计覆盖计数，启动、前台定时和进入后台时仅在本地保存 .exec。" +
            "点击“上传覆盖数据”才会刷新快照并上传全部 pending。服务器地址可覆盖保存，上传凭证由测试包提供。", false));
        form.addView(label("当前 Coverage Build", true));
        summary = label("正在读取本地 Coverage 状态…", false);
        form.addView(summary);
        coverageUpload = action(form, "上传覆盖数据", true, () -> runtime.upload(serverURL.getText().toString()));
        form.addView(label("Coverage 服务 URL", true));
        serverURL = new EditText(this);
        serverURL.setHint("服务器地址，例如 http://192.168.1.2:8765");
        serverURL.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        serverURL.setSingleLine(true);
        styleInput();
        serverURL.setSaveEnabled(false); // Restore only the text explicitly saved through the SDK configuration.
        form.addView(serverURL, new LinearLayout.LayoutParams(-1, -2));
        source = label("", false);
        form.addView(source);
        form.addView(label("受限上传凭证：由当前测试包提供", false));
        save = action(form, "保存地址", false, () -> runtime.saveServerURL(serverURL.getText().toString()));
        restore = action(form, "恢复包内默认地址", false, () -> runtime.restoreServerURL());
        health = action(form, "检查 GET /health", true, () -> runtime.diagnose(serverURL.getText().toString(), false));
        probe = action(form, "上传无业务测试文件", true, () -> runtime.diagnose(serverURL.getText().toString(), true));
        form.addView(label("验证状态", true));
        result = label("等待验证", false);
        result.setBackground(rounded(color(R.color.coverage_console_surface)));
        result.setPadding(dp(14), dp(14), dp(14), dp(14));
        form.addView(result);
        form.addView(label("连接失败时请依次确认 Coverage 服务、服务器地址、当前 Wi-Fi、设备 VPN、AP/VLAN 和系统网络设置。" +
            "Android 暂不支持跨启动合并；恢复默认地址不会清除本地数据。", false));
        Button settings = new Button(this);
        settings.setText("打开系统设置");
        styleButton(settings, false);
        settings.setOnClickListener(view -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            Uri.parse("package:" + getPackageName()))));
        form.addView(settings, new LinearLayout.LayoutParams(-1, -2));
    }

    /** Refresh immutable state only while visible; no Activity reference enters a worker. */
    @Override protected void onStart() {
        super.onStart();
        main.post(refresh);
    }

    /** Remove delayed UI work before the Activity becomes invisible or is destroyed. */
    @Override protected void onStop() {
        main.removeCallbacks(refresh);
        super.onStop();
    }

    /** Preserve in-progress typing during status refresh; explicit configuration results replace the field. */
    private void render(CoverageConsoleState state) {
        // Reusing an immutable snapshot must not keep invalidating text/layout or reset selection every poll.
        if (state == renderedState) return;
        if (renderedURL == null || !state.serverURL.equals(renderedURL) || state.userOverride != renderedOverride ||
            state.configurationRevision != renderedRevision) {
            serverURL.setText(state.serverURL);
            renderedURL = state.serverURL;
            renderedOverride = state.userOverride;
            renderedRevision = state.configurationRevision;
        }
        source.setText(state.userOverride ? "地址来源：用户覆盖地址" : "地址来源：包内默认地址");
        summary.setText(state.summary);
        renderResult(state);
        serverURL.setEnabled(!state.busy && state.canConfigure);
        save.setEnabled(!state.busy && state.canConfigure);
        restore.setEnabled(!state.busy && state.canRestoreDefault);
        health.setEnabled(!state.busy && state.canConfigure);
        probe.setEnabled(!state.busy && state.canUploadProbe);
        coverageUpload.setEnabled(!state.busy && state.canUploadCoverage);
        renderedState = state;
    }

    /** Form actions only forward user intent; the runtime serializes and rejects overlapping operations. */
    private Button action(LinearLayout form, String title, boolean primary, Runnable action) {
        Button button = new Button(this);
        button.setText(title);
        styleButton(button, primary);
        button.setEnabled(false);
        button.setOnClickListener(view -> action.run());
        form.addView(button, new LinearLayout.LayoutParams(-1, -2));
        return button;
    }

    private TextView label(String text, boolean heading) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextSize(heading ? 18 : 14);
        label.setTextColor(color(heading ? R.color.coverage_console_label : R.color.coverage_console_secondary_label));
        label.setPadding(0, dp(heading ? 16 : 8), 0, dp(8));
        if (heading) label.setTypeface(null, Typeface.BOLD);
        else label.setTextIsSelectable(true);
        return label;
    }

    /** Match iOS primary blue/white and secondary surface/blue buttons, preserving native press feedback. */
    private void styleButton(Button button, boolean primary) {
        int accent = color(R.color.coverage_console_accent);
        int surface = color(R.color.coverage_console_surface);
        StateListDrawable background = new StateListDrawable();
        background.addState(new int[]{-android.R.attr.state_enabled},
            rounded(primary ? color(R.color.coverage_console_accent_disabled) : surface));
        background.addState(new int[]{}, rounded(primary ? accent : surface));
        RippleDrawable ripple = new RippleDrawable(ColorStateList.valueOf(color(primary
            ? R.color.coverage_console_primary_ripple : R.color.coverage_console_ripple)), background, null);
        button.setBackgroundTintList(null);
        button.setBackground(new InsetDrawable(ripple, 0, dp(4), 0, dp(4)));
        button.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled}, new int[]{}},
            new int[]{color(primary ? R.color.coverage_console_on_accent : R.color.coverage_console_disabled_label),
                color(primary ? R.color.coverage_console_on_accent : R.color.coverage_console_accent)}));
    }

    /** Give the URL field the same secondary surface and blue focus accent as the iOS form. */
    private void styleInput() {
        StateListDrawable background = new StateListDrawable();
        GradientDrawable focused = rounded(color(R.color.coverage_console_surface));
        focused.setStroke(dp(1), color(R.color.coverage_console_accent));
        background.addState(new int[]{android.R.attr.state_focused}, focused);
        GradientDrawable normal = rounded(color(R.color.coverage_console_surface));
        normal.setStroke(dp(1), color(R.color.coverage_console_border));
        background.addState(new int[]{}, normal);
        serverURL.setBackgroundTintList(null);
        serverURL.setBackground(background);
        serverURL.setTextColor(color(R.color.coverage_console_label));
        serverURL.setHintTextColor(color(R.color.coverage_console_secondary_label));
        serverURL.setPadding(dp(12), dp(10), dp(12), dp(10));
    }

    /** Color only the result heading from a typed presentation state; messages and operation logic stay intact. */
    private void renderResult(CoverageConsoleState state) {
        int tint;
        switch (state.tone) {
            case WORKING: tint = R.color.coverage_console_working; break;
            case SUCCESS: tint = R.color.coverage_console_success; break;
            case FAILURE: tint = R.color.coverage_console_failure; break;
            default: tint = R.color.coverage_console_label;
        }
        SpannableString text = new SpannableString(state.message);
        int firstLine = state.message.indexOf('\n');
        int end = firstLine < 0 ? text.length() : firstLine;
        text.setSpan(new ForegroundColorSpan(color(tint)), 0, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        text.setSpan(new StyleSpan(Typeface.BOLD), 0, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        result.setText(text);
    }

    /** Create a private drawable for each control so state changes cannot tint sibling views. */
    private GradientDrawable rounded(int fill) {
        GradientDrawable background = new GradientDrawable();
        background.setColor(fill);
        background.setCornerRadius(dp(8));
        return background;
    }

    private int color(int resource) { return getResources().getColor(resource); }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
}
