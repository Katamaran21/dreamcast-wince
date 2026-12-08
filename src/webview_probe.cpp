/* Observational trace of the original browser DLL's initialization. */
#include <windows.h>
#include <winsock.h>

extern int InitializeGlobals(void);

static void Record(DWORD stage, DWORD result, DWORD error)
{
    DWORD record[8], bytes;
    HANDLE file;
    record[0] = 0xDC212BA5;
    record[1] = 0x5A574250;
    record[2] = stage;
    record[3] = result;
    record[4] = error;
    record[5] = GetTickCount();
    record[6] = GetCurrentProcessId();
    record[7] = GetCurrentThreadId();
    file = CreateFileW(L"\\webview-probe.bin", GENERIC_WRITE, FILE_SHARE_READ,
                       NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file != INVALID_HANDLE_VALUE)
    {
        SetFilePointer(file, 0, NULL, FILE_END);
        WriteFile(file, record, sizeof(record), &bytes, NULL);
        CloseHandle(file);
    }
    SetLastError(error);
}

extern "C" int ProbeInitializeGlobals(void)
{
    int result = InitializeGlobals();
    DWORD error = GetLastError();
    Record(1, result, error);
    return result;
}

extern "C" int WINAPI ProbeWSAStartup(WORD version, LPWSADATA data)
{
    int result = WSAStartup(version, data);
    DWORD error = GetLastError();
    Record(2, result, error);
    return result;
}
