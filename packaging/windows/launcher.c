/* jdupes-gui.exe: starts the bundled pythonw.exe on jdupes-gui.pyw from the same
   folder, with no console window. A copy of this program named
   autodedupe-manager.exe opens the auto-dedupe manager instead.

   Build (MSYS2 MINGW64):
     gcc -O2 -municode -mwindows -Wall launcher.c -o jdupes-gui.exe -luser32
   Only Windows system DLLs are needed at run time. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

#define MAXPATHW 32768

static int fail(const wchar_t *text)
{
    MessageBoxW(NULL, text, L"jdupes-gui", MB_OK | MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, LPWSTR cmdline, int show)
{
    wchar_t self[MAXPATHW], python[MAXPATHW], script[MAXPATHW], cmd[MAXPATHW];
    (void)inst; (void)prev; (void)show;

    DWORD n = GetModuleFileNameW(NULL, self, MAXPATHW);
    if (n == 0 || n >= MAXPATHW)
        return fail(L"Cannot find the program's own path.");

    wchar_t *base = wcsrchr(self, L'\\');
    if (base == NULL)
        return fail(L"Cannot find the program's folder.");
    const wchar_t *name = base + 1;
    *base = L'\0';                       /* self is now the program's folder */

    _snwprintf(python, MAXPATHW, L"%ls\\pythonw.exe", self);
    _snwprintf(script, MAXPATHW, L"%ls\\jdupes-gui.pyw", self);
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES ||
        GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES)
        return fail(L"pythonw.exe or jdupes-gui.pyw is missing.\n\n"
                    L"Keep the whole jdupes-gui folder together, and do not run this "
                    L"program from inside the zip file. Unzip it first.");

    /* Command line: "pythonw" "script" [autodedupe-manager] [anything passed in] */
    _snwprintf(cmd, MAXPATHW, L"\"%ls\" \"%ls\"", python, script);
    if (_wcsnicmp(name, L"autodedupe", 10) == 0)
        wcscat(cmd, L" autodedupe-manager");
    if (cmdline != NULL && cmdline[0] != L'\0') {
        wcscat(cmd, L" ");
        wcsncat(cmd, cmdline, MAXPATHW - wcslen(cmd) - 2);
    }

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    ZeroMemory(&pi, sizeof pi);
    if (!CreateProcessW(python, cmd, NULL, NULL, FALSE, 0, NULL, self, &si, &pi))
        return fail(L"Could not start jdupes-gui. Keep the whole folder together.");

    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
