package platform.coverage.runtime;

import android.content.Context;
import android.content.SharedPreferences;
import java.net.URI;
import java.util.Locale;

/** Owner-executor confined URL override; credentials remain in original Build envelopes. */
final class CoverageServerConfiguration {
    private final SharedPreferences preferences;

    CoverageServerConfiguration(Context context) {
        this(context.getSharedPreferences("platform.coverage.configuration", Context.MODE_PRIVATE));
    }

    CoverageServerConfiguration(SharedPreferences preferences) { this.preferences = preferences; }

    String override() { return preferences.getString("server_url", null); }

    /** Persist only a validated URL, never a token or Build identity. */
    void save(String url) {
        if (!preferences.edit().putString("server_url", url).commit())
            throw new IllegalStateException("地址保存失败，请重试。");
    }

    /** Removing the override does not touch pending snapshots. */
    void restore() {
        if (!preferences.edit().remove("server_url").commit())
            throw new IllegalStateException("恢复默认地址失败，请重试。");
    }

    /** Same LAN-root boundary as the iOS console; validation never performs DNS or networking. */
    static String normalize(String text) {
        if (text == null || text.trim().isEmpty()) throw new IllegalArgumentException("请输入 Coverage 服务 URL。");
        final URI uri;
        try { uri = new URI(text.trim()); }
        catch (Exception error) { throw new IllegalArgumentException("服务 URL 格式无效，请使用完整的 http:// 或 https:// 地址。"); }
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        if (!scheme.equals("http") && !scheme.equals("https"))
            throw new IllegalArgumentException("服务 URL 只支持 http 或 https。");
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (!allowedHost(host))
            throw new IllegalArgumentException("只允许私有 IPv4、链路本地 IPv4 或 .local 主机。");
        if (uri.getRawUserInfo() != null || uri.getRawQuery() != null || uri.getRawFragment() != null ||
            !(uri.getRawPath().isEmpty() || uri.getRawPath().equals("/")))
            throw new IllegalArgumentException("服务 URL 只能填写主机和端口，不能包含路径、查询参数或账号信息。");
        int port = uri.getPort();
        if (port < -1 || port == 0 || port > 65535 || uri.getRawAuthority().endsWith(":"))
            throw new IllegalArgumentException("服务端口必须位于 1...65535。");
        return scheme + "://" + host + (port == -1 ? "" : ":" + port);
    }

    private static boolean allowedHost(String host) {
        if (host.endsWith(".local")) return host.length() > ".local".length();
        String[] parts = host.split("\\.", -1);
        if (parts.length != 4) return false;
        int[] octets = new int[4];
        for (int i = 0; i < parts.length; i++) {
            if (!parts[i].matches("[0-9]{1,3}")) return false;
            octets[i] = Integer.parseInt(parts[i]);
            if (octets[i] > 255) return false;
        }
        return octets[0] == 10 || (octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31) ||
            (octets[0] == 192 && octets[1] == 168) || (octets[0] == 169 && octets[1] == 254);
    }
}
