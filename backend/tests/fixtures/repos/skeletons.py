"""Fixture repo skeletons (Abschnitt 18.1, B4: "die übrigen mindestens als Gerüst"). The owning modules extend
them via ``tests/fixtures/make_repos.d/<modul>.py`` (new specs) or a CCR (changes here)."""

from tests.fixtures.repo_spec import Author, Commit, RepoSpec

HANA = Author("Hana Fixture", "hana@example.com")
DATE = "2024-05-01T10:00:00+00:00"

TS_FEATURE_SLICED = RepoSpec(
    name="ts-feature-sliced",
    commits=(
        Commit(
            DATE,
            HANA,
            "feat: feature-sliced app",
            {
                "package.json": '{ "name": "fs-app", "private": true, "workspaces": ["packages/*"] }\n',
                "tsconfig.base.json": '{ "compilerOptions": { "baseUrl": ".", "paths": { "@shared/*": ["src/shared/*"] } } }\n',
                "tsconfig.json": '{ "extends": "./tsconfig.base.json" }\n',
                "packages/ui-kit/package.json": '{ "name": "@fs/ui-kit", "main": "index.ts" }\n',
                "packages/ui-kit/index.ts": "export const Button = 'button';\n",
                "src/shared/public_api.ts": "export * from './format';\n",
                "src/shared/format.ts": "export const format = (v: number) => v.toFixed(2);\n",
                "src/features/cart/index.ts": (
                    "import { format } from '@shared/format';\n"
                    "import type { Product } from '../catalog/model';\n"
                    "import { Button } from '@fs/ui-kit';\n"
                    "import './cart.css';\n"
                    "export const total = (p: Product) => format(p.price) + Button;\n"
                ),
                "src/features/cart/cart.css": ".cart { color: inherit; }\n",
                "src/features/catalog/model.ts": (
                    "import type { total } from '../cart/index';\n"
                    "export interface Product { price: number; t?: typeof total }\n"
                ),
                "src/features/catalog/list.ts": (
                    "import { total } from '../cart/index.js';\n"
                    "const lazy = () => import('./model');\n"
                    "const name = 'x';\n"
                    "const computed = () => import(`./${name}`);\n"
                    "const legacy = require('../cart/index');\n"
                    "export const list = [total, lazy, computed, legacy];\n"
                ),
                "src/features/catalog/types.d.ts": "import { Product } from './model';\nexport type P = Product;\n",
                "src/features/checkout/runtime-cycle-a.ts": "import { b } from './runtime-cycle-b';\nexport const a = () => b;\n",
                "src/features/checkout/runtime-cycle-b.ts": "import { a } from './runtime-cycle-a';\nexport const b = () => a;\n",
                "src/umlaut.ts": "const grüße = 'äöü'; // Kommentar nach Umlauten\nexport default grüße;\n",
            },
        ),
    ),
)

PYTHON_HEXAGONAL = RepoSpec(
    name="python-hexagonal",
    commits=(
        Commit(
            DATE,
            HANA,
            "feat: hexagonal service",
            {
                "pyproject.toml": '[project]\nname = "hexa"\nversion = "1.0.0"\ndependencies = ["fastapi", "requests"]\n',
                "hexa/__init__.py": "",
                "hexa/domain/__init__.py": "",
                "hexa/domain/order.py": "from hexa.infrastructure.db import Session\n\n\nclass Order:\n    session = Session\n",
                "hexa/application/__init__.py": "",
                "hexa/application/service.py": "from ..domain.order import Order\n\n\ndef place():\n    return Order()\n",
                "hexa/infrastructure/__init__.py": "",
                "hexa/infrastructure/db.py": "class Session:\n    pass\n",
                "hexa/adapters/__init__.py": "",
                "hexa/adapters/api.py": (
                    "import requests\nfrom fastapi import APIRouter\n\nrouter = APIRouter(prefix='/api/orders')\n\n\n"
                    "@router.get('/{order_id}')\ndef get(order_id: int):\n"
                    "    return requests.get('https://pricing.example.com/api/prices').json()\n"
                ),
            },
        ),
    ),
)

GO_MODULES = RepoSpec(
    name="go-modules",
    commits=(
        Commit(
            DATE,
            HANA,
            "feat: go service",
            {
                "go.mod": "module example.com/shop\n\ngo 1.22\n",
                "cmd/server/main.go": (
                    'package main\n\nimport (\n\t"net/http"\n\n\t"example.com/shop/internal/orders"\n)\n\n'
                    'func main() {\n\thttp.HandleFunc("/api/orders", orders.List)\n\thttp.ListenAndServe(":8080", nil)\n}\n'
                ),
                "internal/orders/handler.go": (
                    'package orders\n\nimport "net/http"\n\nfunc List(w http.ResponseWriter, r *http.Request) {\n'
                    '\tw.Write([]byte("[]"))\n}\n'
                ),
            },
        ),
    ),
)

STYLE_MIXED = RepoSpec(
    name="style-mixed",
    commits=(
        Commit(
            DATE,
            HANA,
            "feat: inconsistent styles",
            {
                "src/a.ts": "export function goodName() {\n  return 'single';\n}\n",
                "src/b.ts": 'export function BadName()\n{\n\treturn "double"\n}\n',
                "src/c.ts": "export function other_name() {\r\n    return 'x';\r\n}\r\n",
                "src/orphan.ts": "export const unused = 1;\n",
                "src/main.ts": "import { goodName } from './a';\nimport { BadName } from './b';\nimport { other_name } from './c';\n"
                "console.log(goodName(), BadName(), other_name());\n",
            },
        ),
    ),
)

POLYGLOT_BROAD = RepoSpec(
    name="polyglot-broad",
    commits=(
        Commit(
            DATE,
            HANA,
            "feat: many languages",
            {
                "rust/src/main.rs": "mod util;\nuse crate::util::helper;\n\nfn main() {\n    helper();\n}\n",
                "rust/src/util.rs": "pub fn helper() {}\n",
                "csharp/App/Program.cs": "using App.Services;\n\nclass Program { static void Main() { new Greeter(); } }\n",
                "csharp/App/Services/Greeter.cs": "namespace App.Services;\n\npublic class Greeter {}\n",
                "php/index.php": "<?php\nrequire_once 'lib.php';\necho greet();\n",
                "php/lib.php": "<?php\nfunction greet() { return 'hi'; }\n",
                "kotlin/Main.kt": 'package demo\n\nfun main() { println("hi") }\n',
                "ruby/app.rb": "require_relative 'lib'\nputs greet\n",
                "ruby/lib.rb": "def greet\n  'hi'\nend\n",
                "cobol/HELLO.cob": "       IDENTIFICATION DIVISION.\n       PROGRAM-ID. HELLO.\n",
            },
        ),
    ),
)

VULN_DEPS = RepoSpec(
    name="vuln-deps",
    commits=(
        Commit(
            DATE,
            HANA,
            "feat: dependencies",
            {
                "package.json": '{\n  "name": "vuln",\n  "dependencies": {\n    "lodash": "4.17.15",\n    "minimist": "0.0.8"\n  }\n}\n',
                "package-lock.json": (
                    '{\n  "name": "vuln",\n  "lockfileVersion": 3,\n  "packages": {\n'
                    '    "node_modules/lodash": { "version": "4.17.15" },\n'
                    '    "node_modules/minimist": { "version": "0.0.8" }\n  }\n}\n'
                ),
                "src/index.js": "const _ = require('lodash');\nmodule.exports = _.merge({}, {});\n",
                "requirements.txt": "django==1.11.0\n",
            },
        ),
    ),
)

SPECS = (TS_FEATURE_SLICED, PYTHON_HEXAGONAL, GO_MODULES, STYLE_MIXED, POLYGLOT_BROAD, VULN_DEPS)
