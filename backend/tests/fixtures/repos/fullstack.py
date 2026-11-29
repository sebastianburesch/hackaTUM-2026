"""Fixture repos ``fullstack-backend`` + ``fullstack-frontend`` (Abschnitt 18.1): two repos forming one system.

- Spring REST API with one endpoint that exists ONLY in ``openapi.yml`` (``GET /api/owners/{id}/visits``)
- Angular-like TS frontend with ``HttpClient`` calls: matching, broken (``/api/vets``) and with a base variable
- shared library by Maven/npm name (``@petshop/shared-model`` published by the backend repo)
- Kafka topic with consumer (``owners.created``) and without consumer (``visits.booked``)
- ``docker-compose.yml`` with a service URL; changes to both ends within 48 h
"""

from tests.fixtures.repo_spec import Author, Commit, RepoSpec

CARA = Author("Cara Backend", "cara@example.com")
DAN = Author("Dan Frontend", "dan@example.com")

B = "src/main/java/de/example/petshop"

POM = """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>de.example</groupId>
  <artifactId>petshop-backend</artifactId>
  <version>2.0.0</version>
  <dependencies>
    <dependency>
      <groupId>org.springframework.kafka</groupId>
      <artifactId>spring-kafka</artifactId>
      <version>3.1.0</version>
    </dependency>
  </dependencies>
</project>
"""

OWNER_CONTROLLER = """package de.example.petshop.owner;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/owners")
public class OwnerController {
    private final OwnerService service;

    public OwnerController(OwnerService service) {
        this.service = service;
    }

    @GetMapping
    public java.util.List<OwnerDto> list() {
        return service.all();
    }

    @GetMapping("/{id}")
    public OwnerDto get(@PathVariable Long id) {
        return service.one(id);
    }

    @PostMapping
    public OwnerDto create(OwnerDto owner) {
        return service.create(owner);
    }
}
"""

OWNER_DTO = """package de.example.petshop.owner;

public record OwnerDto(Long id, String name) {
}
"""

OWNER_SERVICE = """package de.example.petshop.owner;

import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Service;

@Service
public class OwnerService {
    private final KafkaTemplate<String, String> kafka;

    public OwnerService(KafkaTemplate<String, String> kafka) {
        this.kafka = kafka;
    }

    public java.util.List<OwnerDto> all() {
        return java.util.List.of();
    }

    public OwnerDto one(Long id) {
        return new OwnerDto(id, "owner");
    }

    public OwnerDto create(OwnerDto owner) {
        kafka.send("owners.created", owner.name());
        return owner;
    }
}
"""

OWNER_LISTENER = """package de.example.petshop.owner;

import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

@Component
public class OwnerListener {
    @KafkaListener(topics = "owners.created")
    public void onCreated(String name) {
        System.out.println(name);
    }
}
"""

VISIT_SERVICE = """package de.example.petshop.visit;

import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Service;

@Service
public class VisitService {
    private final KafkaTemplate<String, String> kafka;

    public VisitService(KafkaTemplate<String, String> kafka) {
        this.kafka = kafka;
    }

    public void book(Long ownerId) {
        kafka.send("visits.booked", String.valueOf(ownerId));
    }
}
"""

OPENAPI = """openapi: 3.0.3
info:
  title: Petshop API
  version: 2.0.0
servers:
  - url: /
paths:
  /api/owners/{id}/visits:
    get:
      operationId: visitsOfOwner
      responses:
        "200":
          description: visits
      parameters:
        - $ref: "https://example.com/external/parameters.yml#/id"
"""

SHARED_PACKAGE_JSON = """{
  "name": "@petshop/shared-model",
  "version": "2.0.0",
  "main": "index.ts"
}
"""

SHARED_INDEX = """export interface Owner {
  id: number;
  name: string;
}
"""

COMPOSE = """services:
  backend:
    image: petshop/backend:2.0.0
    ports:
      - "8080:8080"
  frontend:
    image: petshop/frontend:2.0.0
    environment:
      API_URL: http://backend:8080/api
"""

FRONT_PACKAGE_JSON = """{
  "name": "petshop-frontend",
  "version": "2.0.0",
  "private": true,
  "dependencies": {
    "@angular/common": "17.0.0",
    "@petshop/shared-model": "1.4.0",
    "rxjs": "7.8.1"
  }
}
"""

TSCONFIG = """{
  // JSONC comment on purpose (tolerant parser)
  "compilerOptions": {
    "baseUrl": "src",
    "paths": { "@app/*": ["app/*"] }
  }
}
"""

ENVIRONMENT = """export const environment = {
  apiUrl: 'http://localhost:8080',
};
"""

OWNER_API = """import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Owner } from '@petshop/shared-model';
import { environment } from '../../environments/environment';

@Injectable({ providedIn: 'root' })
export class OwnerApiService {
  private readonly base = environment.apiUrl;

  constructor(private http: HttpClient) {}

  list() {
    return this.http.get<Owner[]>('/api/owners');
  }

  one(id: number) {
    return this.http.get<Owner>(`/api/owners/${id}`);
  }

  visits(id: number) {
    return this.http.get(`${this.base}/api/owners/${id}/visits`);
  }

  vets() {
    return this.http.get('/api/vets');
  }
}
"""

OWNER_LIST_COMPONENT = """import { Component } from '@angular/core';
import { OwnerApiService } from '@app/owners/owner-api.service';

@Component({ selector: 'app-owner-list', template: '<ul></ul>' })
export class OwnerListComponent {
  constructor(private api: OwnerApiService) {}

  load() {
    this.api.list().subscribe();
  }
}
"""

SPECS = (
    RepoSpec(
        name="fullstack-backend",
        commits=(
            Commit(
                "2024-03-01T09:00:00+00:00",
                CARA,
                "feat: owners api",
                {
                    "pom.xml": POM,
                    f"{B}/owner/OwnerController.java": OWNER_CONTROLLER,
                    f"{B}/owner/OwnerDto.java": OWNER_DTO,
                    f"{B}/owner/OwnerService.java": OWNER_SERVICE,
                    f"{B}/owner/OwnerListener.java": OWNER_LISTENER,
                    "shared-model/package.json": SHARED_PACKAGE_JSON,
                    "shared-model/index.ts": SHARED_INDEX,
                    "docker-compose.yml": COMPOSE,
                },
            ),
            Commit(
                "2024-09-10T11:00:00+00:00",
                CARA,
                "feat: visits and openapi",
                {
                    f"{B}/visit/VisitService.java": VISIT_SERVICE,
                    "src/main/resources/openapi.yml": OPENAPI,
                },
            ),
        ),
    ),
    RepoSpec(
        name="fullstack-frontend",
        commits=(
            Commit(
                "2024-03-02T10:00:00+00:00",
                DAN,
                "feat: owner list",
                {
                    "package.json": FRONT_PACKAGE_JSON,
                    "tsconfig.json": TSCONFIG,
                    "src/environments/environment.ts": ENVIRONMENT,
                    "src/app/owners/owner-api.service.ts": OWNER_API,
                    "src/app/owners/owner-list.component.ts": OWNER_LIST_COMPONENT,
                },
            ),
            Commit(
                "2024-09-11T09:30:00+00:00",
                DAN,
                "feat: show visits",
                {
                    "src/app/owners/owner-api.service.ts": OWNER_API + "\n",
                },
            ),
        ),
    ),
)
