from tests.fixtures.repo_spec import Author, Commit, RepoSpec

SPECS = (
    RepoSpec(
        name="mixed-jvm",
        commits=(
            Commit(
                "2025-03-01T00:00:00+00:00",
                Author("Fixture", "fixture@example.com"),
                "mixed JVM",
                {
                    "src/main/java/demo/JavaService.java": """package demo;
import demo.KotlinController;
public class JavaService {
    public KotlinController controller() { return null; }
}
""",
                    "src/main/kotlin/demo/KotlinController.kt": """package demo
import demo.JavaService
@RestController
@RequestMapping("/api/jvm")
class KotlinController(private val service: JavaService) {
    @GetMapping("/{id}")
    fun show(id: String): JavaService {
        return service
    }
}
""",
                },
            ),
        ),
    ),
)
