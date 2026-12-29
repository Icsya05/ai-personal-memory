using System;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;

public static class VerifySetup {
    public static int Main(string[] args){
        if(args.Length!=3)return 2;
        try{
            Assembly a=Assembly.ReflectionOnlyLoadFrom(Path.GetFullPath(args[0]));
            int count=0;
            foreach(CustomAttributeData x in CustomAttributeData.GetCustomAttributes(a)){
                if(x.Constructor.DeclaringType.FullName=="System.Reflection.AssemblyInformationalVersionAttribute"){
                    count++;
                    if(x.ConstructorArguments.Count!=1 || !String.Equals((string)x.ConstructorArguments[0].Value,args[1],StringComparison.Ordinal))return 3;
                }
            }
            if(count!=1)return 3;
            using(Stream embedded=a.GetManifestResourceStream("Bundle")){
                if(embedded==null)return 4;
                using(SHA256 sha=SHA256.Create()){
                    string digest=BitConverter.ToString(sha.ComputeHash(embedded)).Replace("-","").ToLowerInvariant();
                    if(!String.Equals(digest,args[2],StringComparison.Ordinal))return 4;
                }
            }
            using(Stream bridge=a.GetManifestResourceStream("McpLauncher")){
                if(bridge==null||bridge.ReadByte()!=77||bridge.ReadByte()!=90)return 5;
            }
            return 0;
        }catch(Exception){return 6;}
    }
}
