using CodeConstraints.Rules;

namespace Pricing
{
    [Stateless(Mode = "init")]
    public class Pricer
    {
        public decimal Rate;

        public Pricer(decimal rate) { Rate = rate; }

        public decimal Price(decimal x) => x * Rate;
    }

    public class Auditor
    {
        public void Reset(Pricer p) { p.Rate = 1m; }
    }
}
