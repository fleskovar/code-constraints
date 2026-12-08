using CodeConstraints.Rules;

namespace Svc
{
    [Stateless]
    public class Counter
    {
        public const int Max = 10;
        private int _count;

        public int Peek() => _count + 1;
    }

    [Stateless]
    public class Formatter
    {
        public string Prefix => "#";

        public string Render(int n) => Prefix + n;
    }
}
