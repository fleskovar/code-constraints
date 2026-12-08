using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using CodeConstraints.Rules;

namespace Billing
{
    [Stateless]
    public class Clock
    {
        public long Now() => 0;
    }

    public class Repo
    {
        private readonly Dictionary<string, int> _cache = new Dictionary<string, int>();
    }

    [Immutable]
    public class Settings
    {
        private readonly List<string> _values = new List<string>();
    }

    [Stateless(Mode = "init", Deep = true, Allow = new[] { "Metrics" })]
    public class Invoicer
    {
        private readonly decimal _rate;
        private readonly Guid _id;
        private readonly ImmutableArray<string> _codes;
        private readonly Clock _clock;
        private readonly Metrics _metrics;
        private readonly Repo _repo;
        private readonly List<string> _lines;
        private readonly Settings _settings;

        public Invoicer(decimal rate, Clock clock, Metrics metrics, Repo repo, Settings settings)
        {
            _rate = rate;
            _id = Guid.NewGuid();
            _codes = ImmutableArray<string>.Empty;
            _clock = clock;
            _metrics = metrics;
            _repo = repo;
            _lines = new List<string>();
            _settings = settings;
        }
    }
}
