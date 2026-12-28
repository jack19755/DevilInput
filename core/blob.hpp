// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <filesystem>
#include <stdexcept>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#endif
namespace devil {
struct Blob {
    Blob()=default;
    Blob(const Blob&)=delete;
    Blob& operator=(const Blob&)=delete;
#ifdef _WIN32
    HANDLE file=INVALID_HANDLE_VALUE,section=nullptr;
    const unsigned char* data=nullptr;
    size_t size=0;
    ~Blob(){if(data)UnmapViewOfFile(data);if(section)CloseHandle(section);if(file!=INVALID_HANDLE_VALUE)CloseHandle(file);}
    void open(const std::filesystem::path& path){
        file=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
        LARGE_INTEGER n{};
        if(file==INVALID_HANDLE_VALUE||!GetFileSizeEx(file,&n)||n.QuadPart<64||n.QuadPart>100000000)
            throw std::runtime_error("Cannot open dictionary.bin");
        size=n.QuadPart;
        section=CreateFileMappingW(file,nullptr,PAGE_READONLY,0,0,nullptr);
        if(section)data=static_cast<const unsigned char*>(MapViewOfFile(section,FILE_MAP_READ,0,0,0));
        if(!data)throw std::runtime_error("Cannot map dictionary");
    }
#else
    ~Blob(){if(data)munmap(const_cast<unsigned char*>(data),size);}
    size_t size=0; const unsigned char* data=nullptr;
    void open(const std::filesystem::path& path){
        int fd=::open(path.c_str(),O_RDONLY|O_CLOEXEC);
        if(fd<0)throw std::runtime_error("Cannot open lexicon");
        struct stat st{};
        if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<64||st.st_size>100000000){
            ::close(fd);throw std::runtime_error("Invalid lexicon size");
        }
        size=size_t(st.st_size);
        void* map=mmap(nullptr,size,PROT_READ,MAP_PRIVATE,fd,0);
        ::close(fd);
        if(map==MAP_FAILED)throw std::runtime_error("Cannot map lexicon");
        data=static_cast<const unsigned char*>(map);
    }
#endif
};
}
