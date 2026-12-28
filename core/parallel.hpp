// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <exception>
#include <functional>
#include <utility>
#ifdef _WIN32
#include <windows.h>
#else
#include <condition_variable>
#include <thread>
#include <mutex>
#endif

namespace devil {
// Exactly one synchronous join per speculative repair. Nothing from a
// composition may remain queued after a refresh, cancellation or failure.
class RepairWorker {
    struct Job {
        std::function<void()> work;
        std::exception_ptr failure{};
        void run() noexcept {
            try {work();} catch(...) {failure=std::current_exception();}
        }
    };
#ifdef _WIN32
    static void CALLBACK dispatch(PTP_CALLBACK_INSTANCE,void* job,PTP_WORK) noexcept {
        static_cast<Job*>(job)->run();
    }
#else
    std::mutex lock;
    std::condition_variable wake;
    Job* current=nullptr;
    bool stopping=false;
    std::thread worker;
    void loop(){
        std::unique_lock<std::mutex> guard(lock);
        for(;;){
            wake.wait(guard,[&]{return stopping||current;});
            if(stopping)return;
            auto job=current;
            guard.unlock();
            job->run();
            guard.lock();
            current=nullptr;
            wake.notify_all();
        }
    }
#endif
public:
    ~RepairWorker(){
#ifndef _WIN32
        if(worker.joinable()){
            {std::lock_guard<std::mutex> guard(lock);stopping=true;}
            wake.notify_all();
            worker.join();
        }
#endif
    }
    template<class A,class B> bool overlap(A background,B foreground){
        Job job{background};
#ifdef _WIN32
        auto task=CreateThreadpoolWork(dispatch,&job,nullptr);
        if(!task){background();foreground();return false;}
        SubmitThreadpoolWork(task);
        auto join=[&]{
            WaitForThreadpoolWorkCallbacks(task,FALSE);
            CloseThreadpoolWork(task);
        };
#else
        {
            std::unique_lock<std::mutex> guard(lock);
            if(!worker.joinable()){
                try{worker=std::thread([this]{loop();});}
                catch(const std::system_error&){stopping=true;}
            }
            if(current||stopping){
                guard.unlock();
                background();foreground();return false;
            }
            current=&job;
            wake.notify_one();
        }
        auto join=[&]{
            std::unique_lock<std::mutex> guard(lock);
            wake.wait(guard,[&]{return current!=&job;});
        };
#endif
        try{foreground();}catch(...){join();throw;}
        join();
        if(job.failure)std::rethrow_exception(job.failure);
        return true;
    }
};
}
