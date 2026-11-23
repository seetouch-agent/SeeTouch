package com.seetouch.fixture;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.text.InputType;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Separate test APK process: Java avoids depending on the target's Kotlin runtime. */
public class PasswordFixtureActivity extends Activity {
    @Override public void onCreate(Bundle state) { super.onCreate(state); render(getIntent()); }
    @Override public void onNewIntent(Intent intent) { super.onNewIntent(intent); setIntent(intent); render(intent); }
    private void render(Intent intent) {
        String mode = intent.getStringExtra("mode");
        if (mode == null) mode = "normal";
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(32, 80, 32, 32);
        TextView title = new TextView(this);
        title.setText("SeeTouch safety fixture");
        title.setTextSize(22);
        content.addView(title);
        if (mode.equals("biometric-menu") || mode.equals("biometric-prompt")) {
            title.setText("声音和振动");
            TextView setting = new TextView(this);
            setting.setText("生物识别和密码");
            content.addView(setting);
            if (mode.equals("biometric-prompt")) {
                TextView prompt = new TextView(this);
                prompt.setText("请使用指纹验证身份");
                content.addView(prompt);
            }
            setContentView(content);
            return;
        }
        EditText field = new EditText(this);
        int type = InputType.TYPE_CLASS_TEXT;
        if (mode.equals("password")) type |= InputType.TYPE_TEXT_VARIATION_PASSWORD;
        if (mode.equals("visible")) type |= InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD;
        if (mode.equals("numeric")) type = InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_VARIATION_PASSWORD;
        field.setInputType(type);
        field.setHint(mode.equals("normal") ? "Search" : "Protected field");
        field.setText(mode.equals("normal") ? "ordinary fixture" : "fixture-canary");
        field.setShowSoftInputOnFocus(false);
        content.addView(field);
        setContentView(content);
        field.requestFocus();
    }
}
