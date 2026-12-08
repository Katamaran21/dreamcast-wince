/* Temporary startup diagnostics; Microsoft's Explorer remains the shell. */
#include <windows.h>
#include <objbase.h>

extern DWORD pfnPieLoadRegistrySettings, pfnReadFromURLFile, pfnWriteURLFile;
extern HINSTANCE hInst;
extern int WINAPI WinMain(HINSTANCE, HINSTANCE, LPWSTR, int);
__declspec(dllimport) void WINAPI PieLoadRegistrySettings(void);

typedef struct
{
    DWORD magic1, magic2, instance, previous, show;
    DWORD loadCalls, loadResult, loadError, procCalls;
    DWORD pie, readURL, writeURL, pieError, readError, writeError;
    DWORD storedInstance, storedPie, storedRead, storedWrite, heartbeat;
    WCHAR arguments[128];
    DWORD coInit;
    DWORD dependencies[6], retryResult, retryError;
} EXPLORER_PROBE;
volatile EXPLORER_PROBE g_ExplorerProbe = {0xDC212EA5, 0x5A455850};

HMODULE WINAPI ProbeLoadLibraryW(LPCWSTR path)
{
    HMODULE result = LoadLibraryW(path);
    DWORD error = GetLastError();
    g_ExplorerProbe.loadCalls++;
    g_ExplorerProbe.loadResult = (DWORD)result;
    g_ExplorerProbe.loadError = error;
    if (!result && error == ERROR_DLL_INIT_FAILED && !lstrcmpW(path, L"webview.dll"))
    {
        static LPCWSTR dependencies[] = {L"imgdecmp.dll", L"winsock.dll", L"wininet.dll"};
        DWORD index;
        for (index = 0; index < 3; index++)
        {
            HMODULE dependency = LoadLibraryW(dependencies[index]);
            g_ExplorerProbe.dependencies[index * 2] = (DWORD)dependency;
            g_ExplorerProbe.dependencies[index * 2 + 1] = GetLastError();
            if (dependency)
                FreeLibrary(dependency);
        }
        result = LoadLibraryW(path);
        error = GetLastError();
        g_ExplorerProbe.retryResult = (DWORD)result;
        g_ExplorerProbe.retryError = error;
    }
    SetLastError(error);
    return result;
}

FARPROC WINAPI ProbeGetProcAddressW(HMODULE module, LPCWSTR name)
{
    FARPROC result = GetProcAddressW(module, name);
    DWORD error = GetLastError();
    g_ExplorerProbe.procCalls++;
    if (!lstrcmpW(name, L"PieLoadRegistrySettings"))
    {
        g_ExplorerProbe.pie = (DWORD)result;
        g_ExplorerProbe.pieError = error;
    }
    else if (!lstrcmpW(name, L"ReadFromURLFile"))
    {
        g_ExplorerProbe.readURL = (DWORD)result;
        g_ExplorerProbe.readError = error;
    }
    else if (!lstrcmpW(name, L"WriteURLFile"))
    {
        g_ExplorerProbe.writeURL = (DWORD)result;
        g_ExplorerProbe.writeError = error;
    }
    SetLastError(error);
    return result;
}

static DWORD WINAPI Snapshot(LPVOID parameter)
{
    int count;
    for (count = 0; count < 24; count++)
    {
        g_ExplorerProbe.storedInstance = (DWORD)hInst;
        g_ExplorerProbe.storedPie = pfnPieLoadRegistrySettings;
        g_ExplorerProbe.storedRead = pfnReadFromURLFile;
        g_ExplorerProbe.storedWrite = pfnWriteURLFile;
        g_ExplorerProbe.heartbeat++;
        Sleep(500);
    }
    return 0;
}

int WINAPI ExplorerProbeStartup(HINSTANCE instance, HINSTANCE previous, LPWSTR arguments, int show)
{
    HANDLE thread;
    g_ExplorerProbe.instance = (DWORD)instance;
    g_ExplorerProbe.previous = (DWORD)previous;
    g_ExplorerProbe.show = show;
    g_ExplorerProbe.coInit = (DWORD)PieLoadRegistrySettings;
    if (arguments)
    {
        wcsncpy((LPWSTR)g_ExplorerProbe.arguments, arguments, 127);
        g_ExplorerProbe.arguments[127] = 0;
    }
    thread = CreateThread(NULL, 0, Snapshot, NULL, 0, NULL);
    if (thread)
        CloseHandle(thread);
    return WinMain(instance, previous, arguments, show);
}
