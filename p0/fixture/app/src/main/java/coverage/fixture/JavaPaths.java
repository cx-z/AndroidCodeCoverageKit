package coverage.fixture;

public final class JavaPaths {
    public static int pathA() { return 11; } // GOLD:javaA
    public static int pathB() { return 12; } // GOLD:javaB
    public static int partial(boolean first) { if (first) return 1; else return 2; } // GOLD:javaPartial
}
