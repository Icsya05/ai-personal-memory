using System;
using System.Text.RegularExpressions;

static class ReleaseVersion {
    static readonly Regex Pattern = new Regex(@"^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})(?:-preview\.([1-9][0-9]{0,5}))?$", RegexOptions.CultureInvariant);
    static int[] Parse(string version) {
        Match m=Pattern.Match(version);
        if(!m.Success)throw new ArgumentException("Invalid release version");
        bool stable=!m.Groups[4].Success;
        return new int[]{Int32.Parse(m.Groups[1].Value),Int32.Parse(m.Groups[2].Value),Int32.Parse(m.Groups[3].Value),stable?1:0,stable?0:Int32.Parse(m.Groups[4].Value)};
    }
    public static void Validate(string version){Parse(version);}
    public static int Compare(string a,string b) {
        int[] first=Parse(a),second=Parse(b);
        for(int i=0;i<first.Length;i++)if(first[i]!=second[i])return first[i].CompareTo(second[i]);
        return 0;
    }
}
