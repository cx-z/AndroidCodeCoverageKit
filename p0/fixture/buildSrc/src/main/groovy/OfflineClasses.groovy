import org.gradle.api.DefaultTask
import org.gradle.api.file.*
import org.gradle.api.provider.ListProperty
import org.gradle.api.tasks.*
import org.jacoco.core.instr.Instrumenter
import org.jacoco.core.runtime.OfflineInstrumentationAccessGenerator
import java.util.jar.*

/** P0: late app artifact transform retaining exact selected pre-probe bytes. */
abstract class OfflineClasses extends DefaultTask {
    @InputFiles abstract ListProperty<RegularFile> getJars()
    @InputFiles abstract ListProperty<Directory> getDirectories()
    @OutputFile abstract RegularFileProperty getOutput()
    @OutputDirectory abstract DirectoryProperty getOriginals()
    @Input abstract ListProperty<String> getPrefixes()

    @TaskAction void instrument() {
        def entries = new TreeMap<String, byte[]>()
        directories.get().each { directory ->
            project.fileTree(directory).each { file ->
                def name = directory.asFile.toPath().relativize(file.toPath()).toString()
                if (entries.put(name, file.bytes) != null) throw new IllegalStateException('duplicate class')
            }
        }
        jars.get().each { jar ->
            new JarFile(jar.asFile).withCloseable { archive ->
                archive.entries().each { entry ->
                    if (!entry.directory && entry.name != 'META-INF/MANIFEST.MF' && !entry.name.startsWith('META-INF/versions/')) {
                        def bytes = archive.getInputStream(entry).withCloseable { it.bytes }
                        if (entries.put(entry.name, bytes) != null) throw new IllegalStateException('duplicate entry: ' + entry.name)
                    }
                }
            }
        }
        // Sync removes stale class files from this task-owned diagnostic archive only.
        def staging = new File(temporaryDir, 'originals')
        project.delete(staging)
        entries.each { name, bytes ->
            if (prefixes.get().any { name.startsWith(it) }) {
                def file = new File(staging, name)
                file.parentFile.mkdirs()
                file.bytes = bytes
            }
        }
        project.sync { from staging; into originals }
        def instrumenter = new Instrumenter(new OfflineInstrumentationAccessGenerator())
        output.get().asFile.parentFile.mkdirs()
        new JarOutputStream(new FileOutputStream(output.get().asFile)).withCloseable { jar ->
            entries.each { name, bytes ->
                jar.putNextEntry(new JarEntry(name))
                def selected = name.endsWith('.class') && prefixes.get().any { name.startsWith(it) }
                jar.write(selected ? instrumenter.instrument(bytes, name) : bytes)
                jar.closeEntry()
            }
        }
    }
}
