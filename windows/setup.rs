// SPDX-License-Identifier: GPL-3.0-or-later
//! Single-file installer for 64-bit Windows. Built with a requireAdministrator manifest.
#![windows_subsystem = "windows"]

use std::ffi::{c_void, OsStr, OsString};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Error, ErrorKind, Read, Result, Write};
use std::os::windows::ffi::{OsStrExt, OsStringExt};
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::os::windows::io::{FromRawHandle, OwnedHandle};
use std::path::{Path, PathBuf};
use std::ptr::null_mut;

include!(env!("DEVIL_PAYLOAD_RS"));

const DLL: &str = "DevilInput.dll";
const REQUIRED: &[&str] = &[
    DLL,
    "DevilInput-Preview.exe",
    "characters.json",
    "context.json",
    "context.nn",
    "core.json",
    "dictionary.bin",
    "discourse.json",
    "discourse.nn",
    "english.txt",
    "forward.nn",
    "language.sqlite",
    "lattice.bin",
    "lexical.bin",
    "neural.json",
    "ngram.bin",
    "noisy.json",
    "noisy_fwd.nn",
    "noisy_rev.nn",
    "phrase_prior.bin",
    "reverse.nn",
    "spelling.bin",
    "syllables.json",
    "usage.json",
    "desktop.bin",
    "README.txt",
    "COPYING",
    "NOTICE.md",
];
const RETRY: &str =
    "请切换到其他输入法，关闭预览和正在使用输入法的程序后重试。必要时先注销 Windows 再登录。";

type Handle = *mut c_void;
#[link(name = "user32")]
extern "system" {
    fn MessageBoxW(hwnd: Handle, text: *const u16, title: *const u16, style: u32) -> i32;
}
#[link(name = "shell32")]
extern "system" {
    fn SHGetKnownFolderPath(id: *const u128, flags: u32, token: Handle, path: *mut *mut u16)
        -> i32;
    fn IsUserAnAdmin() -> i32;
}
#[link(name = "ole32")]
extern "system" {
    fn CoTaskMemFree(ptr: Handle);
}
#[link(name = "kernel32")]
extern "system" {
    fn SetLastError(code: u32);
    fn CreateMutexW(attrs: Handle, owner: i32, name: *const u16) -> Handle;
    fn LoadLibraryExW(path: *const u16, file: Handle, flags: u32) -> Handle;
    fn GetProcAddress(module: Handle, name: *const u8) -> *const c_void;
    fn FreeLibrary(module: Handle) -> i32;
    fn AttachConsole(pid: u32) -> i32;
    fn lstrlenW(text: *const u16) -> i32;
}

fn wide(s: impl AsRef<OsStr>) -> Vec<u16> {
    s.as_ref().encode_wide().chain([0]).collect()
}

fn message(text: &str, style: u32) -> i32 {
    unsafe {
        MessageBoxW(
            null_mut(),
            wide(text).as_ptr(),
            wide("混世魔王拼音 2.1.0 · Windows x64").as_ptr(),
            style,
        )
    }
}

fn problem(message: impl Into<String>) -> Error {
    Error::other(message.into())
}

fn target() -> Result<PathBuf> {
    // FOLDERID_ProgramFiles, in Windows GUID byte order. Never trust an environment override.
    const ID: u128 = u128::from_le_bytes([
        0xb6, 0x63, 0x5e, 0x90, 0xbf, 0xc1, 0x4e, 0x49, 0xb2, 0x9c, 0x65, 0xb7, 0x32, 0xd3, 0xd2,
        0x1a,
    ]);
    let mut raw = null_mut();
    unsafe {
        let hr = SHGetKnownFolderPath(&ID, 0, null_mut(), &mut raw);
        if hr < 0 || raw.is_null() {
            CoTaskMemFree(raw.cast());
            return Err(problem(format!("无法获取 Program Files (0x{hr:08X})")));
        }
        let base = PathBuf::from(OsString::from_wide(std::slice::from_raw_parts(
            raw,
            lstrlenW(raw) as usize,
        )));
        CoTaskMemFree(raw.cast());
        let info = fs::symlink_metadata(&base)?;
        if !base.is_absolute() || !info.is_dir() || info.file_attributes() & REPARSE_POINT != 0 {
            return Err(problem("Program Files 目录无效或为重解析点。"));
        }
        Ok(base.join("DevilInput"))
    }
}

fn single_instance() -> Result<OwnedHandle> {
    let name = wide(r"Global\DevilInput.Setup.D870B776-BB1F-467B-BCAB-7FE7EDECCB5E");
    unsafe {
        SetLastError(0);
        let handle = CreateMutexW(null_mut(), 0, name.as_ptr());
        let status = Error::last_os_error();
        if handle.is_null() {
            return Err(status);
        }
        let guard = OwnedHandle::from_raw_handle(handle);
        if status.raw_os_error() == Some(183) {
            return Err(problem("另一个安装器正在运行，请稍后重试。"));
        }
        Ok(guard)
    }
}

fn x64_binary(data: &[u8], dll: bool) -> bool {
    if data.len() < 64 || !data.starts_with(b"MZ") {
        return false;
    }
    let offset = u32::from_le_bytes(data[60..64].try_into().unwrap()) as usize;
    let Some(header) = data.get(offset..offset + 26) else {
        return false;
    };
    let flags = u16::from_le_bytes([header[22], header[23]]);
    header.starts_with(b"PE\0\0\x64\x86")
        && header[24..] == [0x0b, 0x02]
        && flags & 2 != 0
        && (flags & 0x2000 != 0) == dll
}

// Structural self-test only. Publisher identity must be verified outside this installer.
fn verify_payload() -> Result<()> {
    if FILES.len() != REQUIRED.len() {
        return Err(problem("安装包文件数不符。"));
    }
    for &name in REQUIRED {
        let Some(&(_, data)) = std::hint::black_box(FILES)
            .iter()
            .find(|&&(n, _)| n == name)
        else {
            return Err(problem(format!("安装包缺少 {name}")));
        };
        let valid = match name {
            DLL | "DevilInput-Preview.exe" => x64_binary(data, name == DLL),
            "dictionary.bin" => data.starts_with(b"DEVILPY1"),
            "desktop.bin" => data.len() > 136 && data.starts_with(b"DEVSTA21"),
            "language.sqlite" => data.starts_with(b"SQLite format 3\0"),
            "lattice.bin" => data.starts_with(b"DVLAT001"),
            "lexical.bin" => data.starts_with(b"DEVLEX01"),
            "ngram.bin" => data.starts_with(b"HSMWNG18"),
            "phrase_prior.bin" => data.starts_with(b"HSMWpri1"),
            "syllables.json" => data.starts_with(b"["),
            name if name.ends_with(".json") => data.starts_with(b"{"),
            "spelling.bin" => data.starts_with(b"HSMWspell1"),
            "context.nn" => data.starts_with(b"HM16"),
            "discourse.nn" => data.starts_with(b"HSDISC01"),
            "noisy_fwd.nn" | "noisy_rev.nn" => data.starts_with(b"HM14"),
            "forward.nn" | "reverse.nn" => data.starts_with(b"HN1\x13"),
            _ => !data.is_empty(),
        };
        if !valid {
            return Err(problem(format!("安装包内 {name} 格式无效。")));
        }
    }
    Ok(())
}

const REPARSE_POINT: u32 = 0x400;
const OPEN_REPARSE_POINT: u32 = 0x0020_0000;
const BACKUP_SEMANTICS: u32 = 0x0200_0000;
const SHARE_READ: u32 = 1;

fn lock_directory(dir: &Path) -> Result<File> {
    let handle = OpenOptions::new()
        .read(true)
        .share_mode(SHARE_READ | 2)
        .custom_flags(OPEN_REPARSE_POINT | BACKUP_SEMANTICS)
        .open(dir)?;
    let info = handle.metadata()?;
    if !info.is_dir() || info.file_attributes() & REPARSE_POINT != 0 {
        return Err(problem("拒绝操作目录链接或重解析点。"));
    }
    Ok(handle)
}

// Keep all files open without write/delete sharing until the registration DLL returns.
fn checked_files(dir: &Path) -> Result<Vec<File>> {
    for child in fs::read_dir(dir)? {
        let name = child?.file_name();
        if !REQUIRED.iter().any(|&n| name == n) {
            return Err(problem(format!(
                "目录中存在其他文件 {}，已停止操作。",
                name.to_string_lossy()
            )));
        }
    }
    let mut buffer = vec![0u8; 65536];
    let mut locks = Vec::new();
    for &(name, data) in FILES {
        let mut file = OpenOptions::new()
            .read(true)
            .share_mode(SHARE_READ)
            .custom_flags(OPEN_REPARSE_POINT)
            .open(dir.join(name))
            .map_err(|e| problem(format!("无法打开 {name}。如已安装其他版本，请先用原安装包卸载。{e}")))?;
        let info = file.metadata()?;
        if !info.is_file()
            || info.file_attributes() & REPARSE_POINT != 0
            || info.len() != data.len() as u64
        {
            return Err(problem(format!(
                "{name} 与此安装包不符。如已安装其他版本，请先用原安装包卸载。"
            )));
        }
        for chunk in data.chunks(buffer.len()) {
            let block = &mut buffer[..chunk.len()];
            file.read_exact(block)?;
            if block != chunk {
                return Err(problem(format!(
                    "{name} 与此安装包内容不同。如已安装其他版本，请先用原安装包卸载。"
                )));
            }
        }
        locks.push(file);
    }
    Ok(locks)
}

fn register(dir: &Path, add: bool) -> Result<()> {
    let _locks = checked_files(dir)?;
    let dll = wide(dir.join(DLL));
    let entry: &[u8] = if add {
        b"DllRegisterServer\0"
    } else {
        b"DllUnregisterServer\0"
    };
    unsafe {
        // Only load the verified absolute DLL; its imported DLLs come from System32.
        let module = LoadLibraryExW(dll.as_ptr(), null_mut(), 0x800);
        if module.is_null() {
            return Err(Error::last_os_error());
        }
        let function = GetProcAddress(module, entry.as_ptr());
        let result = if function.is_null() {
            Err(Error::last_os_error())
        } else {
            let call: unsafe extern "system" fn() -> i32 = std::mem::transmute(function);
            let hr = call();
            if hr < 0 {
                Err(problem(format!(
                    "{}失败 (HRESULT 0x{hr:08X})",
                    if add {
                        "注册输入法"
                    } else {
                        "注销输入法"
                    }
                )))
            } else {
                Ok(())
            }
        };
        FreeLibrary(module);
        result
    }
}

fn write_new(path: &Path, data: &[u8]) -> Result<()> {
    let mut f = OpenOptions::new()
        .write(true)
        .create_new(true)
        .share_mode(0)
        .open(path)?;
    let result = f.write_all(data).and_then(|_| f.sync_all());
    drop(f);
    if result.is_err() {
        let _ = fs::remove_file(path);
    }
    result
}

fn install(dir: &Path) -> Result<()> {
    match fs::create_dir(dir) {
        Ok(()) => (),
        Err(e) if e.kind() == ErrorKind::AlreadyExists => {
            let _lock = lock_directory(dir)?;
            return register(dir, true);
        }
        Err(e) => return Err(e),
    }
    let lock = match lock_directory(dir) {
        Ok(handle) => handle,
        Err(e) => {
            let _ = fs::remove_dir(dir);
            return Err(e);
        }
    };
    let mut created = Vec::new();
    let result = (|| {
        for &(name, data) in FILES {
            let path = dir.join(name);
            write_new(&path, data)?;
            created.push(path);
        }
        register(dir, true)
    })();
    if let Err(e) = result {
        for path in created.iter().rev() {
            let _ = fs::remove_file(path);
        }
        drop(lock);
        if let Err(cleanup) = fs::remove_dir(dir) {
            return Err(problem(format!("{e}\n回滚时未能清理目录。{cleanup}")));
        }
        return Err(e);
    }
    Ok(())
}

fn uninstall(dir: &Path) -> Result<()> {
    let lock = match lock_directory(dir) {
        Ok(lock) => lock,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(()),
        Err(e) => return Err(e),
    };
    register(dir, false)?;
    // Delete binaries first to detect files mapped by open applications early.
    let mut removed = Vec::new();
    for &name in REQUIRED {
        if let Err(e) = fs::remove_file(dir.join(name)) {
            let rollback = (|| {
                for prev in removed {
                    let data = FILES.iter().find(|&&(n, _)| n == prev).unwrap().1;
                    write_new(&dir.join(prev), data)?;
                }
                register(dir, true)
            })();
            return Err(match rollback {
                Ok(()) => problem(format!("无法删除 {name}，已恢复安装。{e}")),
                Err(other) => problem(format!("无法删除 {name}。{e}\n恢复安装时出错。{other}")),
            });
        }
        removed.push(name);
    }
    drop(lock);
    fs::remove_dir(dir)
}

#[derive(Clone, Copy, PartialEq)]
enum Mode {
    Ask,
    Install,
    Uninstall,
    Verify,
}

fn run(quiet: bool) -> Result<&'static str> {
    let mut mode = Mode::Ask;
    for arg in std::env::args_os().skip(1) {
        if arg == "--quiet" {
            continue;
        }
        mode = match (mode, arg.to_str()) {
            (Mode::Ask, Some("--install")) => Mode::Install,
            (Mode::Ask, Some("--uninstall")) => Mode::Uninstall,
            (Mode::Ask, Some("--verify")) => Mode::Verify,
            _ => {
                return Err(problem(
                    "用法  --install | --uninstall | --verify  [--quiet]",
                ))
            }
        };
    }
    verify_payload()?;
    if mode == Mode::Verify {
        return Ok("PASS  Embedded x64 PE, dictionary and model headers");
    }
    if quiet && mode == Mode::Ask {
        return Err(problem("--quiet 需同时指定操作。"));
    }
    if unsafe { IsUserAnAdmin() } == 0 {
        return Err(problem("请以管理员身份运行安装器。"));
    }
    let _mutex = single_instance()?;
    let dir = target()?;
    if mode == Mode::Ask {
        let exists = match fs::symlink_metadata(&dir) {
            Ok(_) => true,
            Err(e) if e.kind() == ErrorKind::NotFound => false,
            Err(e) => return Err(e),
        };
        mode = if exists {
            match message(
                "发现混世魔王目录。\n\n是  重新注册同一版本\n否  转到卸载确认\n取消  退出",
                0x23,
            ) {
                6 => Mode::Install,
                7 => Mode::Uninstall,
                _ => return Ok(""),
            }
        } else {
            Mode::Install
        };
    }
    if mode == Mode::Install {
        let prompt = format!("将混世魔王拼音安装到 {} 并注册简体中文键盘？\n\n词库和模型在本机运行。安装不会指定默认输入法。请保留本安装器以便卸载。", dir.display());
        if !quiet && message(&prompt, 0x24) != 6 {
            return Ok("");
        }
        install(&dir)?;
        Ok("混世魔王已注册。按 Win + 空格切换。如果列表中未显示，请在「设置 → 时间和语言」下打开简体中文的语言选项，添加「混世魔王」键盘。")
    } else {
        let prompt = format!(
            "确定卸载混世魔王拼音并移除 {} 中的程序、词库和模型？\n\n{RETRY}",
            dir.display()
        );
        if !quiet && message(&prompt, 0x134) != 6 {
            return Ok("");
        }
        uninstall(&dir)?;
        Ok("混世魔王已卸载。")
    }
}

fn main() {
    let quiet = std::env::args_os()
        .skip(1)
        .any(|a| a == "--quiet" || a == "--verify");
    if quiet {
        unsafe {
            AttachConsole(u32::MAX);
        }
    }
    match run(quiet) {
        Ok(text) if quiet => {
            let _ = writeln!(io::stdout(), "{text}");
        }
        Ok(text) if !text.is_empty() => {
            message(text, 0x40);
        }
        Ok(_) => (),
        Err(e) => {
            let text = format!("操作未完成。\n{e}\n\n如文件被占用，{RETRY}");
            if quiet {
                let _ = writeln!(io::stderr(), "{text}");
            } else {
                message(&text, 0x10);
            }
            std::process::exit(1);
        }
    }
}
