import std.algorithm : sort, sum;
import std.conv : to;
import std.range : iota;
import std.stdio : writeln;

// Lightweight template-heavy sample to give compile-time tracking a clearer signal
// alongside hello.d while still building in well under a second.
auto computeSquares(T)(size_t n)
{
    T[] values;
    values.reserve(n);
    foreach (i; 0 .. n)
        values ~= to!T(i * i);
    sort(values);
    return values;
}

void main()
{
    auto ints = computeSquares!long(256);
    auto floats = computeSquares!double(128);
    writeln("ints=", ints.length, " sum=", sum(ints), " floats=", floats.length);
}
