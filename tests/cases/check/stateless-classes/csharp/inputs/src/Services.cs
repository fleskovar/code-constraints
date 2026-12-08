namespace App.Services
{
    public class Formatter
    {
        public const string Prefix = "#";

        public string Render(int n) => Prefix + n;
    }

    public class Pricing
    {
        public const int Max = 10;
        private int _count;

        public int Next() => _count + 1;
    }

    public class LegacyCache
    {
        private int _hits;
    }
}
