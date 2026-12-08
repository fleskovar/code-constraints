using CodeConstraints.Rules;

namespace Svc
{
    [Stateless(Mode = "constants")]
    public class Counter
    {
        public const int Max = 10;
        private static readonly string Unit = "items";
        private int _count;

        public string Peek() => (_count + Max) + " " + Unit;
    }
}
