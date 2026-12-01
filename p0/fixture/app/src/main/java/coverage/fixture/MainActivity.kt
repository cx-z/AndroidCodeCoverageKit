package coverage.fixture

import android.app.Activity
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import java.io.File
import java.io.FileOutputStream
import kotlin.coroutines.*
import org.jacoco.agent.rt.RT

/** P0 only: manual paths and local snapshot export; no network or production SDK. */
class MainActivity : Activity() {
    private lateinit var status: TextView
    private val paths = KotlinPaths()
    private var sequence = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        status = TextView(this)
        fun button(label: String, action: () -> Unit) {
            layout.addView(Button(this).apply { text = label; setOnClickListener { action() } })
        }
        button("Kotlin A") {
            status.text = "${paths.pathA()} ${paths.choice(1)} ${paths.inlineCall()} ${paths.lambda()} ${coverage.enabled.Shared().pathA()} ${coverage.external.Shared.pathA()} ${coverage.disabled.Disabled.value()}"
            status.append(" ${paths.initialized} ${paths.safePath("a")} ${KotlinPaths.answer()} ${ObjectPath.answer()} ${DefaultPathImpl().answer()}")
        }
        button("Java A") { status.text = "${JavaPaths.pathA()} ${JavaPaths.partial(true)}" }
        button("Kotlin B") { status.text = "${paths.pathB()} ${paths.choice(2)} ${paths.safePath(null)} ${SameFile().pathB()} ${coverage.enabled.Shared().pathB()} ${coverage.external.Shared.pathB()}" }
        button("Java B") { status.text = "${JavaPaths.pathB()} ${JavaPaths.partial(false)}" }
        button("Suspend") {
            (suspend { paths.resumed() }).startCoroutine(object : Continuation<Int> {
                override val context = EmptyCoroutineContext
                override fun resumeWith(result: Result<Int>) { status.text = result.toString() }
            })
        }
        button("Resume") { KotlinPaths.pending?.resume(9); KotlinPaths.pending = null }
        button("Snapshot") { snapshot() }
        layout.addView(status)
        setContentView(layout)
    }

    /** Synchronous diagnostic export only; production queue belongs to T09. */
    private fun snapshot() {
        try {
            val start = System.nanoTime()
            val bytes = RT.getAgent().getExecutionData(false)
            val dir = File(filesDir, "p0").apply { mkdirs() }
            val file = File(dir, "snapshot-${++sequence}.exec")
            FileOutputStream(file).use { it.write(bytes); it.fd.sync() }
            status.text = "saved ${bytes.size} bytes ${(System.nanoTime() - start) / 1000000} ms ${file.name}"
        } catch (error: Exception) {
            status.text = "FAILED ${error.javaClass.simpleName}: ${error.message}"
        }
    }
}
