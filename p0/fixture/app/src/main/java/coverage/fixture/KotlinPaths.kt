package coverage.fixture

import coverage.enabled.inlineType
import kotlin.coroutines.*

class KotlinPaths {
    val initialized = 7 // GOLD:property
    fun pathA(value: Int = 21): Int = value + initialized // GOLD:kotlinA
    fun pathB(): Int = 22 // GOLD:kotlinB
    fun choice(value: Int): Int = when (value) { 1 -> 1; else -> 2 } // GOLD:when
    fun inlineCall(): Boolean = inlineType<String>("fixture") // GOLD:inlineCall
    fun lambda(): Int = listOf(1).map { it + 1 }.first() // GOLD:lambda
    fun safePath(value: String?): Int = value?.length ?: -1 // GOLD:safeElvis
    suspend fun resumed(): Int {
        val value = suspendCoroutine<Int> { pending = it } // GOLD:suspend
        return value + 1 // GOLD:resume
    }
    companion object {
        var pending: Continuation<Int>? = null
        fun answer(): Int = 61 // GOLD:companion
    }
}

class SameFile {
    fun pathB(): Int = 81 // GOLD:sameFileB
}
