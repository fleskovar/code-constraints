using System;
using System.Collections.Generic;
using CodeConstraints.Rules;

namespace Pricing
{
    [Stateless(Mode = "init")]
    public class Pricer
    {
        private decimal _rate;
        private readonly List<decimal> _history;
        private readonly Lazy<string> _label;

        public Pricer(decimal rate)
        {
            _rate = rate;
            _history = new List<decimal>();
            _label = new Lazy<string>(() => "x" + rate);
        }

        public decimal Quote(decimal amount) => amount * _rate;

        public decimal Total(IEnumerable<decimal> xs)
        {
            var sum = 0m;
            foreach (var x in xs) { sum += x; }
            return sum;
        }

        public void Retune(decimal rate) { _rate = rate; }

        public void Remember(decimal amount) { _history.Add(amount); }

        public string Label() => _label.Value;
    }
}
