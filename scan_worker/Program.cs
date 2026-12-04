using System.Net.Http;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Xml.Linq;
using NAPS2.Images;
using NAPS2.Images.Gdi;
using NAPS2.Scan;

namespace ScanWorker;

internal static class Program
{
    private static readonly Driver[] SupportedDrivers =
    [
        Driver.Wia,
        Driver.Twain,
        Driver.Escl
    ];

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        WriteIndented = true
    };

    [STAThread]
    private static int Main(string[] args)
    {
        return RunAsync(args).GetAwaiter().GetResult();
    }

    private static async Task<int> RunAsync(string[] args)
    {
        if (args.Length == 0 || HasFlag(args, "--help") || HasFlag(args, "-h"))
        {
            PrintUsage();
            return args.Length == 0 ? 2 : 0;
        }

        bool isList = HasFlag(args, "--list");
        bool isScan = HasFlag(args, "--scan");
        bool isProbeIp = HasFlag(args, "--probe-ip");

        int modeCount = (isList ? 1 : 0) + (isScan ? 1 : 0) + (isProbeIp ? 1 : 0);
        if (modeCount != 1)
        {
            Console.Error.WriteLine("Error: Debe especificar exactamente un modo: --list, --scan o --probe-ip.");
            PrintUsage();
            return 2;
        }

        if (isProbeIp)
        {
            return await HandleProbeIpAsync(args);
        }

        using var scanningContext = new ScanningContext(new GdiImageContext());
        scanningContext.SetUpWin32Worker();

        var controller = new ScanController(scanningContext);

        if (isList)
        {
            return await HandleListAsync(controller);
        }

        return await HandleScanAsync(controller, args);
    }

    private static async Task<int> HandleProbeIpAsync(string[] args)
    {
        string? ip = null;
        for (int i = 0; i < args.Length; i++)
        {
            if (string.Equals(args[i], "--probe-ip", StringComparison.OrdinalIgnoreCase))
            {
                if (!TryReadValue(args, ref i, args[i], out ip, out var err))
                {
                    Console.WriteLine(JsonSerializer.Serialize(new ProbeFailure(false, err), JsonOptions));
                    return 2;
                }
            }
        }

        ip = ip?.Trim();
        if (string.IsNullOrWhiteSpace(ip))
        {
            Console.WriteLine(JsonSerializer.Serialize(new ProbeFailure(false, "Debe indicar una dirección IP válida."), JsonOptions));
            return 2;
        }

        var endpoints = new (string BaseUrl, string CapabilitiesUrl)[]
        {
            ($"http://{ip}:80/eSCL", $"http://{ip}:80/eSCL/ScannerCapabilities"),
            ($"http://{ip}:8080/eSCL", $"http://{ip}:8080/eSCL/ScannerCapabilities"),
            ($"https://{ip}:443/eSCL", $"https://{ip}:443/eSCL/ScannerCapabilities")
        };

        using var handler = new HttpClientHandler
        {
            ServerCertificateCustomValidationCallback = HttpClientHandler.DangerousAcceptAnyServerCertificateValidator
        };
        using var client = new HttpClient(handler)
        {
            Timeout = TimeSpan.FromSeconds(3)
        };

        foreach (var (baseUrl, capUrl) in endpoints)
        {
            try
            {
                using var response = await client.GetAsync(capUrl);
                if (!response.IsSuccessStatusCode)
                {
                    continue;
                }

                string xml = await response.Content.ReadAsStringAsync();
                if (string.IsNullOrWhiteSpace(xml))
                {
                    continue;
                }

                string model = ExtractMakeAndModelFromEsclXml(xml);
                var result = new ProbeSuccess(
                    Exito: true,
                    Id: baseUrl,
                    Nombre: $"{model} ({ip})",
                    Driver: "escl",
                    Ip: ip
                );
                Console.WriteLine(JsonSerializer.Serialize(result, JsonOptions));
                return 0;
            }
            catch
            {
                // Probar el siguiente puerto/esquema estándar eSCL
            }
        }

        Console.WriteLine(JsonSerializer.Serialize(
            new ProbeFailure(false, $"No se detectó un escáner eSCL en {ip} (puertos 80, 8080, 443)."),
            JsonOptions));
        return 1;
    }

    private static string ExtractMakeAndModelFromEsclXml(string xml)
    {
        var doc = XDocument.Parse(xml);
        string? makeAndModel = doc.Descendants()
            .FirstOrDefault(el => string.Equals(el.Name.LocalName, "MakeAndModel", StringComparison.OrdinalIgnoreCase))
            ?.Value
            ?.Trim();

        if (!string.IsNullOrWhiteSpace(makeAndModel))
        {
            return makeAndModel;
        }

        string? manufacturer = doc.Descendants()
            .FirstOrDefault(el => string.Equals(el.Name.LocalName, "Manufacturer", StringComparison.OrdinalIgnoreCase))
            ?.Value
            ?.Trim();

        return !string.IsNullOrWhiteSpace(manufacturer) ? manufacturer : "Escáner eSCL";
    }

    private static async Task<int> HandleListAsync(ScanController controller)
    {
        var allDevices = new List<ScannerInfo>();

        foreach (var driver in SupportedDrivers)
        {
            try
            {
                var devices = await controller.GetDeviceList(driver);
                foreach (var device in devices)
                {
                    allDevices.Add(new ScannerInfo(
                        device.ID,
                        device.Name,
                        FormatDriverName(device.Driver)
                    ));
                }
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine($"Aviso al enumerar escáneres {FormatDriverName(driver)}: {ex.Message}");
            }
        }

        Console.WriteLine(JsonSerializer.Serialize(allDevices, JsonOptions));
        return 0;
    }

    private static async Task<int> HandleScanAsync(ScanController controller, string[] args)
    {
        if (!TryParseScanArgs(args, out var parsed, out var parseError))
        {
            Console.Error.WriteLine($"Error de argumentos: {parseError}");
            PrintUsage();
            return 2;
        }

        ScanDevice? targetDevice;
        if (parsed.Driver == Driver.Escl && IsHttpUrl(parsed.DeviceId))
        {
            targetDevice = new ScanDevice(Driver.Escl, parsed.DeviceId, parsed.DeviceId, ConnectionUri: parsed.DeviceId);
        }
        else
        {
            targetDevice = await FindDeviceAsync(controller, parsed.DeviceId, parsed.Driver);
        }

        if (targetDevice is null)
        {
            Console.Error.WriteLine($"Error: No se encontró ningún escáner con id '{parsed.DeviceId}'.");
            return 1;
        }

        Directory.CreateDirectory(parsed.OutDir);

        PaperSource paperSource;
        if (parsed.Source == "feeder")
        {
            paperSource = parsed.Duplex ? PaperSource.Duplex : PaperSource.Feeder;
        }
        else
        {
            if (parsed.Duplex)
            {
                Console.Error.WriteLine("Aviso: --duplex true se ignora cuando --source es glass.");
            }
            paperSource = PaperSource.Flatbed;
        }

        var options = new ScanOptions
        {
            Device = targetDevice,
            Driver = targetDevice.Driver,
            PaperSource = paperSource,
            Dpi = parsed.Dpi
        };

        var savedFiles = new List<string>();
        int pageIndex = 0;

        try
        {
            await foreach (var image in controller.Scan(options))
            {
                using (image)
                {
                    pageIndex++;
                    string filePath = Path.Combine(parsed.OutDir, $"page_{pageIndex:D4}.png");
                    image.Save(filePath, ImageFileFormat.Png);
                    savedFiles.Add(filePath);
                }
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Error durante el escaneo: {ex.Message}");
            return 1;
        }

        var result = new ScanResult(
            targetDevice.ID,
            targetDevice.Name,
            FormatDriverName(targetDevice.Driver),
            savedFiles.Count,
            savedFiles
        );

        Console.WriteLine(JsonSerializer.Serialize(result, JsonOptions));
        return 0;
    }

    private static bool IsHttpUrl(string value) =>
        Uri.TryCreate(value, UriKind.Absolute, out var uri)
        && (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps);

    private static async Task<ScanDevice?> FindDeviceAsync(
        ScanController controller,
        string deviceId,
        Driver? preferredDriver)
    {
        var driversToQuery = preferredDriver.HasValue
            ? [preferredDriver.Value]
            : SupportedDrivers;

        foreach (var driver in driversToQuery)
        {
            try
            {
                var devices = await controller.GetDeviceList(driver);
                var match = devices.FirstOrDefault(d => string.Equals(d.ID, deviceId, StringComparison.Ordinal))
                    ?? devices.FirstOrDefault(d => string.Equals(d.ID, deviceId, StringComparison.OrdinalIgnoreCase));

                if (match is not null)
                {
                    return match;
                }
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine($"Aviso al buscar dispositivo en {FormatDriverName(driver)}: {ex.Message}");
            }
        }

        return null;
    }

    private static bool TryParseScanArgs(string[] args, out ScanArgs parsed, out string error)
    {
        parsed = default!;
        error = string.Empty;

        string? deviceId = null;
        string source = "glass";
        bool duplex = false;
        int dpi = 300;
        string? outDir = null;
        Driver? driver = null;

        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i];
            switch (arg)
            {
                case "--scan":
                    break;
                case "--device":
                case "--id":
                    if (!TryReadValue(args, ref i, arg, out deviceId, out error)) return false;
                    break;
                case "--source":
                    if (!TryReadValue(args, ref i, arg, out var rawSource, out error)) return false;
                    source = rawSource.Trim().ToLowerInvariant();
                    if (source is not ("feeder" or "glass"))
                    {
                        error = $"Valor inválido para --source: '{rawSource}'. Use 'feeder' o 'glass'.";
                        return false;
                    }
                    break;
                case "--duplex":
                    if (!TryReadValue(args, ref i, arg, out var rawDuplex, out error)) return false;
                    if (!bool.TryParse(rawDuplex, out duplex))
                    {
                        error = $"Valor inválido para --duplex: '{rawDuplex}'. Use 'true' o 'false'.";
                        return false;
                    }
                    break;
                case "--dpi":
                    if (!TryReadValue(args, ref i, arg, out var rawDpi, out error)) return false;
                    if (!int.TryParse(rawDpi, out dpi) || dpi <= 0)
                    {
                        error = $"Valor inválido para --dpi: '{rawDpi}'. Debe ser un entero positivo.";
                        return false;
                    }
                    break;
                case "--out":
                    if (!TryReadValue(args, ref i, arg, out outDir, out error)) return false;
                    break;
                case "--driver":
                    if (!TryReadValue(args, ref i, arg, out var rawDriver, out error)) return false;
                    driver = rawDriver.Trim().ToLowerInvariant() switch
                    {
                        "wia" => Driver.Wia,
                        "twain" => Driver.Twain,
                        "escl" => Driver.Escl,
                        _ => null
                    };
                    if (driver is null)
                    {
                        error = $"Valor inválido para --driver: '{rawDriver}'. Use 'wia', 'twain' o 'escl'.";
                        return false;
                    }
                    break;
                default:
                    error = $"Argumento desconocido: '{arg}'.";
                    return false;
            }
        }

        if (string.IsNullOrWhiteSpace(deviceId))
        {
            error = "El argumento --device <id> es obligatorio en modo --scan.";
            return false;
        }

        if (string.IsNullOrWhiteSpace(outDir))
        {
            error = "El argumento --out <carpeta> es obligatorio en modo --scan.";
            return false;
        }

        parsed = new ScanArgs(deviceId, source, duplex, dpi, outDir, driver);
        return true;
    }

    private static bool TryReadValue(
        string[] args,
        ref int index,
        string flag,
        out string value,
        out string error)
    {
        if (index + 1 >= args.Length)
        {
            value = string.Empty;
            error = $"Falta el valor para el argumento {flag}.";
            return false;
        }

        index++;
        value = args[index];
        error = string.Empty;
        return true;
    }

    private static bool HasFlag(string[] args, string flag) =>
        args.Any(a => string.Equals(a, flag, StringComparison.OrdinalIgnoreCase));

    private static string FormatDriverName(Driver driver) => driver switch
    {
        Driver.Twain => "TWAIN",
        Driver.Wia => "WIA",
        Driver.Escl => "eSCL",
        _ => driver.ToString()
    };

    private static void PrintUsage()
    {
        Console.Error.WriteLine("""
            Uso:
              scan_worker --list
              scan_worker --probe-ip <ip>
              scan_worker --scan --device <id> --source <feeder|glass> --duplex <true|false> --dpi <int> --out <carpeta> [--driver <wia|twain|escl>]
            """);
    }

    private sealed record ScanArgs(
        string DeviceId,
        string Source,
        bool Duplex,
        int Dpi,
        string OutDir,
        Driver? Driver);

    private sealed record ScannerInfo(
        [property: JsonPropertyName("id")] string Id,
        [property: JsonPropertyName("name")] string Name,
        [property: JsonPropertyName("driver")] string Driver);

    private sealed record ProbeSuccess(
        [property: JsonPropertyName("exito")] bool Exito,
        [property: JsonPropertyName("id")] string Id,
        [property: JsonPropertyName("nombre")] string Nombre,
        [property: JsonPropertyName("driver")] string Driver,
        [property: JsonPropertyName("ip")] string Ip);

    private sealed record ProbeFailure(
        [property: JsonPropertyName("exito")] bool Exito,
        [property: JsonPropertyName("error")] string Error);

    private sealed record ScanResult(
        [property: JsonPropertyName("deviceId")] string DeviceId,
        [property: JsonPropertyName("deviceName")] string DeviceName,
        [property: JsonPropertyName("driver")] string Driver,
        [property: JsonPropertyName("count")] int Count,
        [property: JsonPropertyName("files")] List<string> Files);
}
