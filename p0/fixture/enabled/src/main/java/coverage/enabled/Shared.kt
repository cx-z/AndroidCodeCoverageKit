package coverage.enabled

inline fun <reified T> inlineType(value: Any): Boolean = value is T // GOLD:inline
class Shared {
    fun pathA(): Int = 31 // GOLD:enabledA
    fun pathB(): Int = 32 // GOLD:enabledB
}
