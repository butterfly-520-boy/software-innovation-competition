#include <jni.h>
#include "llama.h"
#include <atomic>
#include <chrono>
#include <mutex>
#include <string>
#include <vector>
#include <algorithm>
#if defined(__aarch64__)
#include <sys/auxv.h>
#include <asm/hwcap.h>
#endif

namespace {
std::mutex guard;
std::once_flag initialized;
std::atomic<bool> cancelled{false};
llama_model *model=nullptr;
llama_context *ctx=nullptr;
const llama_vocab *vocab=nullptr;
std::vector<llama_token> cached_prompt;
std::chrono::steady_clock::time_point deadline;
bool aborted(void *) {return cancelled.load() || std::chrono::steady_clock::now()>deadline;}
std::string text(JNIEnv *env,jstring s){const char *p=env->GetStringUTFChars(s,nullptr);std::string value(p);env->ReleaseStringUTFChars(s,p);return value;}
void fail(JNIEnv *env,const char *message){env->ThrowNew(env->FindClass("java/lang/IllegalStateException"),message);}
void release(){if(ctx)llama_free(ctx);if(model)llama_model_free(model);ctx=nullptr;model=nullptr;vocab=nullptr;cached_prompt.clear();}
}

extern "C" JNIEXPORT jstring JNICALL Java_com_example_digitalselection_offline_PhoneNative_load(JNIEnv *env,jobject,jstring path){
    std::lock_guard<std::mutex> lock(guard);
    try{
#if defined(__aarch64__)
        if(!(getauxval(AT_HWCAP)&HWCAP_ASIMDDP))return env->NewStringUTF("This native runtime requires an ARM64 dot-product CPU");
#else
        // The x86_64 UI instrumentation artifact intentionally cannot run the phone model.
        return env->NewStringUTF("Phone model requires ARM64 dot-product CPU; this is an emulator UI test build");
#endif
        release();cancelled=false;std::call_once(initialized,[]{llama_backend_init();});
        auto params=llama_model_default_params();params.n_gpu_layers=0;params.load_mode=LLAMA_LOAD_MODE_MMAP;
        model=llama_model_load_from_file(text(env,path).c_str(),params);
        if(!model)return env->NewStringUTF("Unable to load GGUF on this device");
        auto cp=llama_context_default_params();cp.n_ctx=2048;cp.n_batch=128;cp.n_ubatch=128;cp.n_threads=4;cp.n_threads_batch=4;
        ctx=llama_init_from_model(model,cp);
        if(!ctx){release();return env->NewStringUTF("Unable to allocate model context");}
        vocab=llama_model_get_vocab(model);llama_set_abort_callback(ctx,aborted,nullptr);
        return env->NewStringUTF("ok");
    }catch(...){release();return env->NewStringUTF("Native model initialization failed");}
}

extern "C" JNIEXPORT jstring JNICALL Java_com_example_digitalselection_offline_PhoneNative_generate(JNIEnv *env,jobject,jstring prompt,jstring grammar,jint max_tokens,jlong timeout_ms){
    std::lock_guard<std::mutex> lock(guard);
    if(!ctx){fail(env,"Phone model is not loaded");return nullptr;}
    deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(std::min<int64_t>(60000,std::max<int64_t>(1,timeout_ms)));
    llama_sampler *sampler=nullptr;
    try{
        const auto p=text(env,prompt);const auto g=text(env,grammar);
        const int count=-llama_tokenize(vocab,p.data(),p.size(),nullptr,0,true,true);
        if(count<=0 || count>1850){fail(env,"Saved evidence exceeds the local context budget");return nullptr;}
        std::vector<llama_token> tokens(count);
        const int n=llama_tokenize(vocab,p.data(),p.size(),tokens.data(),tokens.size(),true,true);
        if(n<0){fail(env,"Unable to tokenize local evidence");return nullptr;}
        int common=0;
        while(common<std::min((int)cached_prompt.size(),n-1) && cached_prompt[common]==tokens[common])++common;
        if(common==0 || !llama_memory_seq_rm(llama_get_memory(ctx),0,common,-1)){llama_memory_clear(llama_get_memory(ctx),true);common=0;}
        cached_prompt.clear();
        for(int i=common;i<n;i+=128){
            if(aborted(nullptr)){fail(env,"Local inference stopped or timed out");return nullptr;}
            auto batch=llama_batch_get_one(tokens.data()+i,std::min(128,n-i));
            if(llama_decode(ctx,batch)!=0){fail(env,"Local prompt processing stopped");return nullptr;}
        }
        cached_prompt=tokens;
        sampler=llama_sampler_chain_init(llama_sampler_chain_default_params());
        auto constraint=llama_sampler_init_grammar(vocab,g.c_str(),"root");
        if(!constraint){llama_sampler_free(sampler);fail(env,"Invalid local action grammar");return nullptr;}
        llama_sampler_chain_add(sampler,constraint);llama_sampler_chain_add(sampler,llama_sampler_init_greedy());
        std::string output;bool ended=false;
        for(int i=0;i<std::min(128,std::max(1,(int)max_tokens));++i){
            if(aborted(nullptr)){llama_sampler_free(sampler);fail(env,"Local inference stopped or timed out");return nullptr;}
            llama_token token=llama_sampler_sample(sampler,ctx,-1);
            if(llama_vocab_is_eog(vocab,token)){ended=true;break;}
            char piece[256];int size=llama_token_to_piece(vocab,token,piece,sizeof(piece),0,true);
            if(size<0){llama_sampler_free(sampler);fail(env,"Local output token too long");return nullptr;}
            output.append(piece,size);
            auto batch=llama_batch_get_one(&token,1);
            if(llama_decode(ctx,batch)!=0){llama_sampler_free(sampler);fail(env,"Local inference interrupted");return nullptr;}
        }
        llama_sampler_free(sampler);
        if(!ended){fail(env,"Local action exceeded output token limit");return nullptr;}
        return env->NewStringUTF(output.c_str());
    }catch(...){if(sampler)llama_sampler_free(sampler);fail(env,"Local inference failed");return nullptr;}
}
extern "C" JNIEXPORT void JNICALL Java_com_example_digitalselection_offline_PhoneNative_cancel(JNIEnv *,jobject){cancelled=true;}
extern "C" JNIEXPORT void JNICALL Java_com_example_digitalselection_offline_PhoneNative_reset(JNIEnv *,jobject){cancelled=false;}
extern "C" JNIEXPORT void JNICALL Java_com_example_digitalselection_offline_PhoneNative_unload(JNIEnv *,jobject){cancelled=true;std::lock_guard<std::mutex> lock(guard);release();}
