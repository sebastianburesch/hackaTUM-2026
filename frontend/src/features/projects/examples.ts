/** Example projects for the empty state (Abschnitt 29, FE-01) [POC]. */
import type { RepoIn } from "./api";

export interface ExampleProject {
  id: "artemis" | "petclinic";
  name: string;
  repos: RepoIn[];
}

export const EXAMPLES: ExampleProject[] = [
  { id: "artemis", name: "Artemis", repos: [{ url: "https://github.com/ls1intum/Artemis", key: "artemis", role: "monorepo" }] },
  {
    id: "petclinic",
    name: "Spring Petclinic",
    repos: [
      { url: "https://github.com/spring-petclinic/spring-petclinic-rest", key: "backend", role: "backend" },
      { url: "https://github.com/spring-petclinic/spring-petclinic-angular", key: "frontend", role: "frontend" },
    ],
  },
];
