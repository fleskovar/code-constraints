using CodeConstraints.Rules;

namespace Pricing
{
    [Stateless(Mode = "init")]
    public class Pricer
    {
        private readonly decimal _rate;

        public Pricer(decimal rate) { _rate = rate; }

        public decimal Price(decimal amount) { return amount * _rate; }
    }
}
