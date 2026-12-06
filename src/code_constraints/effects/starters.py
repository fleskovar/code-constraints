"""Starter packs of library effect rules (spec 12; proposal 4.4).

A pack maps call-target globs to a classification, per language. Two packs are
always on — the standard library of each language — because without them every
`len()` and `string.Join` would be an unknown call. The others are opt-in from
`.cdec/effects.yaml` (`packs: [sqlalchemy, httpx]`), and `cdec init` style
tooling can copy any of them into the file to be edited.

Field meanings are those of spec section 12.2. The keys are matched with shell
globs against the call targets a walker produces: the receiver's resolved type
plus the method (`sqlalchemy.orm.Session.add`), the import-resolved callee
(`datetime.datetime.now`), or the receiver path (`self.db.save`).
"""

from __future__ import annotations

from typing import Any

Rule = dict[str, Any]

# ------------------------------------------------------------------ python

_PY_PURE_BUILTINS = (
    "abs", "all", "any", "ascii", "bin", "bool", "bytearray", "bytes", "callable",
    "chr", "complex", "dict", "dir", "divmod", "enumerate", "filter", "float",
    "format", "frozenset", "getattr", "hasattr", "hash", "hex", "id", "int",
    "isinstance", "issubclass", "iter", "len", "list", "map", "max", "min", "oct",
    "ord", "pow", "range", "repr", "reversed", "round", "set", "slice", "sorted",
    "str", "sum", "tuple", "type", "vars", "zip", "super", "object", "property",
    "staticmethod", "classmethod", "next", "NotImplemented",
    "functools.*", "itertools.*", "operator.*", "math.*", "statistics.*",
    "dataclasses.replace", "dataclasses.field", "dataclasses.asdict",
    "dataclasses.astuple", "copy.copy", "copy.deepcopy", "typing.*",
    "collections.*", "decimal.Decimal", "fractions.Fraction", "enum.*",
    "re.compile", "re.match", "re.search", "re.fullmatch", "re.findall",
    "re.finditer", "re.sub", "re.split", "re.escape", "json.dumps", "json.loads",
    "os.path.join", "os.path.basename", "os.path.dirname", "os.path.splitext",
    "os.path.normpath", "os.fspath", "pathlib.Path", "pathlib.Path.with_*",
    "pathlib.Path.relative_to", "pathlib.Path.joinpath", "warnings.warn",
    "textwrap.*", "string.*", "abc.*", "contextlib.suppress", "hashlib.*",
    "base64.*", "struct.pack", "struct.unpack", "bisect.bisect*", "heapq.nlargest",
    "heapq.nsmallest", "dataclasses.dataclass", "pathlib.PurePath*",
    "datetime.timedelta", "datetime.date", "datetime.datetime",
    "datetime.datetime.fromisoformat", "datetime.datetime.strptime",
    "datetime.date.fromisoformat", "uuid.UUID", "*Error", "*Exception",
)

PYTHON_STDLIB: dict[str, Rule] = {
    **{name: {"pure": True} for name in _PY_PURE_BUILTINS},
    # Exceptions are built to be raised; constructing one is not an effect.
    "BaseException": {"pure": True},
    # Non-determinism: clocks, randomness, the environment.
    "time.time": {"effects": ["N"]},
    "time.time_ns": {"effects": ["N"]},
    "time.monotonic*": {"effects": ["N"]},
    "time.perf_counter*": {"effects": ["N"]},
    "time.sleep": {"effects": ["N"]},
    "datetime.datetime.now": {"effects": ["N"]},
    "datetime.datetime.utcnow": {"effects": ["N"]},
    "datetime.datetime.today": {"effects": ["N"]},
    "datetime.date.today": {"effects": ["N"]},
    "random.*": {"effects": ["N"]},
    "secrets.*": {"effects": ["N"]},
    "uuid.uuid1": {"effects": ["N"]},
    "uuid.uuid4": {"effects": ["N"]},
    "os.getenv": {"effects": ["N"]},
    "os.environ.get": {"effects": ["N"]},
    "os.urandom": {"effects": ["N"]},
    # Console and files.
    "print": {"effects": ["W"], "lane": "stdout", "lane_kind": "resource"},
    "input": {"effects": ["R"], "lane": "stdin", "lane_kind": "resource"},
    "open": {"effects": ["R", "W"], "lane": "files", "lane_kind": "resource",
             "target": "{arg0}"},
    "pathlib.Path.read_*": {"effects": ["R"], "lane": "files", "lane_kind": "resource"},
    "pathlib.Path.write_*": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "pathlib.Path.exists": {"effects": ["R"], "lane": "files", "lane_kind": "resource"},
    "pathlib.Path.mkdir": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "pathlib.Path.unlink": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "os.remove": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "os.makedirs": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "shutil.*": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "json.dump": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "json.load": {"effects": ["R"], "lane": "files", "lane_kind": "resource"},
    "subprocess.*": {"effects": ["W"], "lane": "processes", "lane_kind": "resource"},
    "logging.*": {"effects": ["W"], "lane": "log", "lane_kind": "resource"},
    "logging.getLogger": {"pure": True, "returns": "logging.Logger"},
    "logging.Logger.*": {"effects": ["W"], "lane": "log", "lane_kind": "resource"},
    "sqlite3.connect": {"effects": ["R"], "lane": "db", "lane_kind": "resource"},
    "socket.*": {"effects": ["R", "W"], "lane": "network", "lane_kind": "resource"},
    "urllib.request.urlopen": {"effects": ["R"], "lane": "http", "lane_kind": "resource"},
    # Concurrency primitives.
    "asyncio.create_task": {"async": True, "lane": "event loop", "lane_kind": "resumer",
                            "effects": ["E"]},
    "asyncio.ensure_future": {"async": True, "lane": "event loop", "lane_kind": "resumer",
                              "effects": ["E"]},
    "asyncio.gather": {"join": True},
    "asyncio.sleep": {"step": "internal", "resume": "after the delay"},
    "asyncio.to_thread": {"context": "thread pool"},
    "asyncio.Lock": {"pure": True},
    "asyncio.Queue.put*": {"effects": ["E"], "lane": "queue", "lane_kind": "queue"},
    "asyncio.Queue.get*": {"effects": ["R"], "lane": "queue", "lane_kind": "queue"},
    "queue.Queue.put*": {"effects": ["E"], "lane": "queue", "lane_kind": "queue"},
    "queue.Queue.get*": {"effects": ["R"], "lane": "queue", "lane_kind": "queue"},
    "threading.Thread": {"pure": True},
    "threading.Thread.start": {"effects": ["E"], "lane": "threads", "lane_kind": "resumer"},
    "threading.Lock": {"pure": True},
    "threading.Lock.acquire": {"guard": "lock", "role": "acquire"},
    "threading.Lock.release": {"guard": "lock", "role": "release"},
}

SQLALCHEMY: dict[str, Rule] = {
    "sqlalchemy.orm.Session.add*": {"effects": ["W"], "lane": "db", "lane_kind": "resource",
                                    "target": "{arg0}"},
    "sqlalchemy.orm.Session.delete": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "sqlalchemy.orm.Session.merge": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "sqlalchemy.orm.Session.commit": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "sqlalchemy.orm.Session.flush": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "sqlalchemy.orm.Session.execute": {"effects": ["R", "W"], "lane": "db",
                                       "lane_kind": "resource", "sql": True},
    "sqlalchemy.orm.Session.get": {"effects": ["R"], "lane": "db", "lane_kind": "resource"},
    "sqlalchemy.orm.Session.query": {"effects": ["R"], "lane": "db", "lane_kind": "resource"},
    "sqlalchemy.orm.Session.scalar*": {"effects": ["R"], "lane": "db", "lane_kind": "resource"},
    "sqlalchemy.orm.Session.begin": {"guard": "transaction", "strength": "READ COMMITTED",
                                     "lane": "db"},
    "sqlalchemy.select": {"pure": True},
}

HTTPX: dict[str, Rule] = {
    **{f"httpx.{verb}": {"effects": ["R"], "lane": "http", "lane_kind": "resource",
                         "target": "{arg0}"} for verb in ("get", "head", "options")},
    **{f"httpx.{verb}": {"effects": ["W"], "lane": "http", "lane_kind": "resource",
                         "target": "{arg0}"} for verb in ("post", "put", "patch", "delete")},
    "httpx.*Client": {"pure": True},
    **{f"httpx.*Client.{verb}": {"effects": ["R"], "lane": "http", "lane_kind": "resource",
                                 "target": "{arg0}"} for verb in ("get", "head", "options")},
    **{f"httpx.*Client.{verb}": {"effects": ["W"], "lane": "http", "lane_kind": "resource",
                                 "target": "{arg0}"}
       for verb in ("post", "put", "patch", "delete", "request", "send")},
}

REQUESTS: dict[str, Rule] = {
    **{f"requests.{verb}": {"effects": ["R"], "lane": "http", "lane_kind": "resource",
                            "target": "{arg0}"} for verb in ("get", "head", "options")},
    **{f"requests.{verb}": {"effects": ["W"], "lane": "http", "lane_kind": "resource",
                            "target": "{arg0}"}
       for verb in ("post", "put", "patch", "delete", "request")},
    "requests.Session": {"pure": True},
}

AIOKAFKA: dict[str, Rule] = {
    "aiokafka.AIOKafkaProducer.send*": {"effects": ["E"], "lane": "kafka",
                                        "lane_kind": "queue", "target": "{arg0}",
                                        "publishes": True},
    "aiokafka.AIOKafkaConsumer.getone": {"effects": ["R"], "lane": "kafka",
                                         "lane_kind": "queue"},
    "aiokafka.AIOKafkaConsumer.getmany": {"effects": ["R"], "lane": "kafka",
                                          "lane_kind": "queue"},
}

REDIS: dict[str, Rule] = {
    **{f"redis.*Redis.{m}": {"effects": ["R"], "lane": "cache", "lane_kind": "resource",
                             "target": "{arg0}"} for m in ("get", "mget", "hget", "exists")},
    **{f"redis.*Redis.{m}": {"effects": ["W"], "lane": "cache", "lane_kind": "resource",
                             "target": "{arg0}"}
       for m in ("set", "mset", "hset", "delete", "expire", "incr", "decr")},
}

# ------------------------------------------------------------------ c#

_CS_PURE = (
    "string.*", "String.*", "System.String.*", "Math.*", "System.Math.*", "MathF.*",
    "System.Linq.Enumerable.*", "Enumerable.*", "Guid.Parse", "int.Parse",
    "int.TryParse", "double.Parse", "decimal.Parse", "TimeSpan.*", "Convert.*",
    "nameof", "System.Text.StringBuilder*", "StringBuilder*", "Tuple.Create",
    "ArgumentNullException.ThrowIfNull", "*Exception", "Mathf.*",
)

DOTNET_BCL: dict[str, Rule] = {
    **{name: {"pure": True} for name in _CS_PURE},
    "DateTime.Now": {"effects": ["N"]},
    "DateTime.UtcNow": {"effects": ["N"]},
    "DateTimeOffset.Now": {"effects": ["N"]},
    "DateTimeOffset.UtcNow": {"effects": ["N"]},
    "System.DateTime.Now": {"effects": ["N"]},
    "System.DateTime.UtcNow": {"effects": ["N"]},
    "Guid.NewGuid": {"effects": ["N"]},
    "System.Guid.NewGuid": {"effects": ["N"]},
    "Random.*": {"effects": ["N"]},
    "System.Random.*": {"effects": ["N"]},
    "Environment.GetEnvironmentVariable": {"effects": ["N"]},
    "Stopwatch.*": {"effects": ["N"]},
    "Console.Write*": {"effects": ["W"], "lane": "stdout", "lane_kind": "resource"},
    "Console.Read*": {"effects": ["R"], "lane": "stdin", "lane_kind": "resource"},
    "System.Console.Write*": {"effects": ["W"], "lane": "stdout", "lane_kind": "resource"},
    "File.Read*": {"effects": ["R"], "lane": "files", "lane_kind": "resource"},
    "File.Exists": {"effects": ["R"], "lane": "files", "lane_kind": "resource"},
    "File.Write*": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "File.Append*": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "File.Delete": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "File.Copy": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "File.Move": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "Directory.Create*": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "System.IO.File.Read*": {"effects": ["R"], "lane": "files", "lane_kind": "resource"},
    "System.IO.File.Write*": {"effects": ["W"], "lane": "files", "lane_kind": "resource"},
    "HttpClient.Get*": {"effects": ["R"], "lane": "http", "lane_kind": "resource",
                          "target": "{arg0}"},
    "HttpClient.Post*": {"effects": ["W"], "lane": "http", "lane_kind": "resource",
                          "target": "{arg0}"},
    "HttpClient.Put*": {"effects": ["W"], "lane": "http", "lane_kind": "resource",
                          "target": "{arg0}"},
    "HttpClient.Delete*": {"effects": ["W"], "lane": "http", "lane_kind": "resource",
                          "target": "{arg0}"},
    "HttpClient.Send*": {"effects": ["W"], "lane": "http", "lane_kind": "resource",
                          "target": "{arg0}"},
    "Task.Run": {"async": True, "lane": "thread pool", "lane_kind": "resumer",
                 "effects": ["E"], "context": "thread pool"},
    "Task.WhenAll": {"join": True},
    "Task.Delay": {"step": "internal", "resume": "after the delay"},
    "Interlocked.*": {"atomic": True, "effects": ["M"]},
    "System.Threading.Interlocked.*": {"atomic": True, "effects": ["M"]},
    "SemaphoreSlim.WaitAsync": {"guard": "semaphore", "role": "acquire"},
    "SemaphoreSlim.Release": {"guard": "semaphore", "role": "release"},
    "Debug.*": {"pure": True},
    "ILogger.Log*": {"effects": ["W"], "lane": "log", "lane_kind": "resource"},
}

EFCORE: dict[str, Rule] = {
    "*DbContext.SaveChanges*": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "*DbContext.Add*": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "*DbContext.Remove*": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "*DbContext.Update*": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "*DbContext.Find*": {"effects": ["R"], "lane": "db", "lane_kind": "resource"},
    "DbSet*.Add*": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "DbSet*.Remove*": {"effects": ["W"], "lane": "db", "lane_kind": "resource"},
    "DbSet*.Find*": {"effects": ["R"], "lane": "db", "lane_kind": "resource"},
    "*.Database.BeginTransaction*": {"guard": "transaction", "lane": "db"},
}

#: Confluent's .NET client. Opt-in: `IConsumer`/`IProducer` are common names.
CONFLUENT_KAFKA: dict[str, Rule] = {
    "IProducer<*>.Produce*": {"effects": ["E"], "lane": "kafka", "lane_kind": "queue",
                              "target": "{arg0}", "publishes": True},
    "IConsumer<*>.Subscribe": {"effects": ["R"], "lane": "kafka", "lane_kind": "queue",
                               "target": "{arg0}"},
    "IConsumer<*>.Consume": {"effects": ["R"], "lane": "kafka", "lane_kind": "queue"},
    "IConsumer<*>.Commit": {"effects": ["W"], "lane": "kafka", "lane_kind": "queue"},
}

#: Stripe.net. Opt-in: `CustomerService` and friends are common project names.
STRIPE_DOTNET: dict[str, Rule] = {
    **{f"{svc}.{verb}*": {"effects": [kind], "lane": "stripe", "lane_kind": "resource"}
       for svc in ("PaymentIntentService", "ChargeService", "RefundService", "CustomerService",
                   "SubscriptionService", "InvoiceService", "Stripe.PaymentIntentService",
                   "Stripe.ChargeService", "Stripe.RefundService", "Stripe.CustomerService",
                   "Stripe.SubscriptionService", "Stripe.InvoiceService")
       for verb, kind in (("Create", "W"), ("Update", "W"), ("Cancel", "W"), ("Capture", "W"),
                          ("Delete", "W"), ("Get", "R"), ("List", "R"))},
    "*CreateOptions": {"pure": True},
}

UNITY: dict[str, Rule] = {
    "UnityEngine.Random.*": {"effects": ["N"]},
    "Random.Range": {"effects": ["N"]},
    "Random.value": {"effects": ["N"]},
    "Time.time": {"effects": ["N"]},
    "Time.deltaTime": {"effects": ["N"]},
    "WaitFor*": {"ignore": True},
    "UnityEngine.WaitFor*": {"ignore": True},
    "WaitForSeconds": {"ignore": True, "resume": "≥ {arg0} s scaled"},
    "UnityEngine.WaitForSeconds": {"ignore": True, "resume": "≥ {arg0} s scaled"},
    "WaitForSecondsRealtime": {"ignore": True, "resume": "≥ {arg0} s real"},
    "WaitForEndOfFrame": {"ignore": True, "resume": "end of frame"},
    "WaitForFixedUpdate": {"ignore": True, "resume": "next fixed update"},
    "Renderer.material": {"returns": "UnityEngine.Material"},
    "Renderer.sharedMaterial": {"returns": "UnityEngine.Material"},
    "UnityEngine.Renderer.material": {"returns": "UnityEngine.Material"},
    "UnityEngine.Renderer.sharedMaterial": {"returns": "UnityEngine.Material"},
    "Debug.Log*": {"effects": ["W"], "lane": "log", "lane_kind": "resource"},
    "Object.Instantiate": {"effects": ["M"], "lane": "scene", "lane_kind": "resource"},
    "Object.Destroy": {"effects": ["M"], "lane": "scene", "lane_kind": "resource"},
    "Instantiate": {"effects": ["M"], "lane": "scene", "lane_kind": "resource"},
    "Destroy": {"effects": ["M"], "lane": "scene", "lane_kind": "resource"},
    "Material.Set*": {"effects": ["M"], "lane": "material", "lane_kind": "object"},
    "UnityEngine.Material.Set*": {"effects": ["M"], "lane": "material", "lane_kind": "object"},
}

# ------------------------------------------------------------------ typescript

NODE_POSTGRES: dict[str, Rule] = {
    "Pool.query": {"sql": True, "lane": "db", "lane_kind": "resource",
                   "returns": "Promise<QueryResult>"},
    "Client.query": {"sql": True, "lane": "db", "lane_kind": "resource",
                     "returns": "Promise<QueryResult>"},
    "PoolClient.query": {"sql": True, "lane": "db", "lane_kind": "resource",
                         "returns": "Promise<QueryResult>"},
    "Pool.connect": {"lane": "db", "lane_kind": "resource", "creates": True,
                     "returns": "Promise<PoolClient>"},
    "PoolClient.release": {"pure": True},
}

TYPESCRIPT_STDLIB: dict[str, Rule] = {
    "Math.random": {"effects": ["N"]},
    "Date.now": {"effects": ["N"]},
    "Math.*": {"pure": True},
    "JSON.*": {"pure": True},
    "Number": {"pure": True},
    "String": {"pure": True},
    "Array.*": {"pure": True},
    "Object.*": {"pure": True},
    "console.*": {"effects": ["W"], "lane": "stdout", "lane_kind": "resource"},
    "fetch": {"effects": ["R", "W"], "lane": "http", "lane_kind": "resource",
              "target": "{arg0}", "returns": "Promise<Response>"},
    "setTimeout": {"effects": ["E"], "lane": "scheduler", "lane_kind": "resumer"},
    "setImmediate": {"effects": ["E"], "lane": "scheduler", "lane_kind": "resumer"},
    "setInterval": {"effects": ["E"], "lane": "scheduler", "lane_kind": "resumer"},
    "clearTimeout": {"effects": ["E"], "lane": "scheduler", "lane_kind": "resumer"},
    "clearInterval": {"effects": ["E"], "lane": "scheduler", "lane_kind": "resumer"},
    "queueMicrotask": {"effects": ["E"], "lane": "scheduler", "lane_kind": "resumer"},
    "process.nextTick": {"effects": ["E"], "lane": "scheduler", "lane_kind": "resumer"},
    "PromiseConstructor.all": {"join": True},
    "Promise.all": {"join": True},
    "PromiseConstructor.allSettled": {"join": True},
    "Promise.allSettled": {"join": True},
    "Promise.race": {"join": True},
    "Promise.any": {"join": True},
    "Promise.resolve": {"pure": True},
    "Promise.reject": {"pure": True},
    "*Error": {"pure": True},
    "Response.*": {"pure": True},  # the body of a response `fetch` already read
}

#: name -> (language, rules). The `default` packs are always on.
PACKS: dict[str, tuple[str, dict[str, Rule]]] = {
    "python-stdlib": ("python", PYTHON_STDLIB),
    "sqlalchemy": ("python", SQLALCHEMY),
    "httpx": ("python", HTTPX),
    "requests": ("python", REQUESTS),
    "aiokafka": ("python", AIOKAFKA),
    "redis": ("python", REDIS),
    "dotnet-bcl": ("csharp", DOTNET_BCL),
    "efcore": ("csharp", EFCORE),
    "unity": ("csharp", UNITY),
    "confluent-kafka": ("csharp", CONFLUENT_KAFKA),
    "stripe-dotnet": ("csharp", STRIPE_DOTNET),
    "typescript-stdlib": ("typescript", TYPESCRIPT_STDLIB),
    "node-postgres": ("typescript", NODE_POSTGRES),
}
#: Packs whose patterns are fully qualified, so they cannot match anything but
#: the library they describe. `unity` names bare `Random`, `Time` and
#: `Instantiate`, so it stays opt-in.
DEFAULT_PACKS: tuple[str, ...] = (
    "python-stdlib", "sqlalchemy", "httpx", "requests", "aiokafka", "redis",
    "dotnet-bcl", "efcore", "typescript-stdlib", "node-postgres",
)
