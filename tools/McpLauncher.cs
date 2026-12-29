using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading.Tasks;

class McpLauncher {
    // ProcessStartInfo.ArgumentList is unavailable in the installed .NET Framework.
    // Quote every argument following Windows CreateProcess rules, including trailing slashes.
    static string Quote(string argument) {
        var result=new StringBuilder("\"");int slashes=0;
        foreach(char c in argument){
            if(c=='\\'){slashes++;continue;}
            if(c=='"'){result.Append('\\',slashes*2+1);result.Append(c);slashes=0;continue;}
            result.Append('\\',slashes);slashes=0;result.Append(c);
        }
        result.Append('\\',slashes*2);result.Append('"');return result.ToString();
    }
    static void Relay(Stream from,Stream to) {
        byte[] buffer=new byte[8192];int n;
        while((n=from.Read(buffer,0,buffer.Length))>0){to.Write(buffer,0,n);to.Flush();}
    }
    static int Main(string[] args) {
        try {
            string root=AppDomain.CurrentDomain.BaseDirectory;
            string marker=Path.Combine(root,"active-version.txt");
            string version=File.ReadAllText(marker).Trim();
            ReleaseVersion.Validate(version);
            string exe=Path.Combine(root,version,"MemoryMCP.exe");
            if(!File.Exists(exe))throw new IOException("Active bridge unavailable");
            string[] quoted=Array.ConvertAll(args,Quote);
            using(var child=new Process()){
                child.StartInfo=new ProcessStartInfo(exe,String.Join(" ",quoted)){
                    UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,
                    RedirectStandardOutput=true,RedirectStandardError=true
                };
                child.Start();
                // Keep wire protocol verbatim. Never print diagnostics to stdout.
                Task input=Task.Factory.StartNew(()=>{
                    try{using(var sink=child.StandardInput.BaseStream){Relay(Console.OpenStandardInput(),sink);}}
                    catch(IOException){}catch(InvalidOperationException){}
                });
                Task output=Task.Factory.StartNew(()=>{Stream to=Console.OpenStandardOutput();Relay(child.StandardOutput.BaseStream,to);});
                Task error=Task.Factory.StartNew(()=>{Stream to=Console.OpenStandardError();Relay(child.StandardError.BaseStream,to);});
                child.WaitForExit();Task.WaitAll(output,error);return child.ExitCode;
            }
        }catch(Exception e){Console.Error.WriteLine("Shiyi MCP launcher: "+e.Message);return 1;}
    }
}
