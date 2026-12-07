package platform.coverage.runtime;

import android.content.SharedPreferences;
import java.lang.reflect.Proxy;
import java.util.HashMap;
import java.util.Map;
import org.junit.Test;
import static org.junit.Assert.*;

public class CoverageServerConfigurationTest {
    @Test public void normalizesLANRootsLikeIOS() {
        assertEquals("http://192.168.1.2:8765", CoverageServerConfiguration.normalize(" HTTP://192.168.1.2:8765/ "));
        for (String host : new String[]{"10.0.0.1", "172.16.0.1", "172.31.255.255", "169.254.1.1", "coverage.local"})
            assertEquals("https://" + host, CoverageServerConfiguration.normalize("https://" + host));
        assertEquals("http://host.local:65535", CoverageServerConfiguration.normalize("http://HOST.local:65535"));
    }

    @Test public void rejectsPublicHostsAndNonRootURLs() {
        for (String value : new String[]{"", "192.168.1.1", "ftp://10.0.0.1", "http://127.0.0.1", "http://8.8.8.8",
            "http://172.15.0.1", "http://172.32.0.1", "http://10.0.0.256", "http://10.0.0.1.evil.com",
            "http://example.com", "http://[::1]", "http://user:secret@10.0.0.1", "http://10.0.0.1/path",
            "http://10.0.0.1?token=secret", "http://10.0.0.1#fragment", "http://10.0.0.1:0",
            "http://10.0.0.1:65536", "http://10.0.0.1:", "http://10.0.0.1:-1", "http://.local"}) {
            try {
                CoverageServerConfiguration.normalize(value);
                fail("Accepted invalid URL: " + value);
            } catch (IllegalArgumentException expected) {
                assertFalse(expected.getMessage().contains("secret"));
            }
        }
    }

    @Test public void savesOnlyURLAndRestoresPackageFallbackAcrossOwners() {
        Map<String, Object> values = new HashMap<>();
        // Interface proxies keep this a JVM test of the actual store, without a fake Android process.
        SharedPreferences.Editor editor = (SharedPreferences.Editor)Proxy.newProxyInstance(getClass().getClassLoader(),
            new Class<?>[]{SharedPreferences.Editor.class}, (object, method, args) -> {
                switch (method.getName()) {
                    case "putString": values.put((String)args[0], args[1]); return object;
                    case "remove": values.remove(args[0]); return object;
                    case "commit": return true;
                    default: throw new AssertionError(method.getName());
                }
            });
        SharedPreferences preferences = (SharedPreferences)Proxy.newProxyInstance(getClass().getClassLoader(),
            new Class<?>[]{SharedPreferences.class}, (object, method, args) -> {
                if (method.getName().equals("edit")) return editor;
                if (method.getName().equals("getString")) return values.getOrDefault(args[0], args[1]);
                throw new AssertionError(method.getName());
            });
        CoverageServerConfiguration first = new CoverageServerConfiguration(preferences);
        assertNull(first.override());
        first.save(CoverageServerConfiguration.normalize("http://10.0.0.2:8765/"));
        CoverageServerConfiguration reopened = new CoverageServerConfiguration(preferences);
        assertEquals("http://10.0.0.2:8765", reopened.override());
        assertEquals(1, values.size());
        reopened.restore();
        assertNull(first.override());
        assertTrue(values.isEmpty());
    }
}
