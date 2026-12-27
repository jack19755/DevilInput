// SPDX-License-Identifier: GPL-3.0-or-later
// Conditional character LM. Row 0 is the boundary, not a candidate.
#pragma once
#include <filesystem>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace hsmw {
constexpr int H = 64, MAXLEN = 32, MAXGROUP = 512, MAXVOCAB = 16384;
constexpr uint32_t MAGIC=0x13314e48;
using Token = uint16_t;
struct alignas(32) Row {float v[H]{};};
struct Features {
    int rows[9];
};
struct Net {
    int groups=0, vocab=0;
    std::vector<int> start,group;
    std::vector<Row> input,output;
    std::vector<float> bias;

    void create(const std::vector<int>& sizes, int extra=0) {
        if (sizes.empty() || sizes.size()>1024) throw std::runtime_error("Invalid syllable count");
        groups=sizes.size()+1;
        start={0,1};
        group={0};
        for(int n:sizes){
            if(n<=0 || n>MAXGROUP || int(group.size())+n>MAXVOCAB)
                throw std::runtime_error("Invalid group");
            group.insert(group.end(),n,start.size()-1);
            start.push_back(int(group.size()));
        }
        vocab=int(group.size());
        input.resize(4*vocab+4*groups+extra);
        output.resize(vocab);
        bias.resize(vocab);
    }

    // The model sees earlier committed characters and the future *syllables*
    // of the current composition only. The word being predicted is masked.
    Features features(const Token *prev, const Token *py) const {
        int off=4*vocab;
        return {{prev[-1],vocab+prev[-2],2*vocab+prev[-3],
                 off+py[0],off+groups+py[1],off+groups*2+py[2],off+groups*3+py[3],
                 3*vocab+prev[-4],3*vocab+prev[-5]}};
    }
    static inline float scale(int j){return j<7 ? 1.f : .45f;}
    void hidden(const Features& f, Row& h) const {
        for(int j=0;j<9;j++){
            const Row& r=input[f.rows[j]];
            float k=scale(j);
            for(int a=0;a<H;a++) h.v[a]+=r.v[a]*k;
        }
        for(float &x:h.v) x=std::tanh(x);
    }
    // Returns log normalizer, leaves unnormalized scores in z.
    float logits(int p,const Row &h,float *z) const {
        int lo=start[p],hi=start[p+1];
        float maxval=-1e30f;
        for(int i=lo;i<hi;i++){
            float s=0;
            const Row& w=output[i];
            for(int k=0;k<H;k++) s+=w.v[k]*h.v[k];
            z[i-lo]=s+bias[i];
            maxval=std::max(maxval,z[i-lo]);
        }
        float norm=0;
        for(int j=0;j<hi-lo;j++) norm+=std::exp(z[j]-maxval);
        return maxval+std::log(norm);
    }
    // Symmetric per-row int8 quantization; retain a float scale for each row.
    void save(const std::string& path, uint32_t format=MAGIC) const {
        std::ofstream out(path,std::ios::binary|std::ios::trunc);
        auto write=[&](const auto &v){out.write(reinterpret_cast<const char*>(&v),sizeof(v));};
        write(format);write(H);write(groups);
        for(int i=1;i<groups;i++)write(start[i+1]-start[i]);
        for(const auto *layer:{&input,&output}){
            for(const auto& r:*layer){
                float absmax=0;
                for(float x:r.v) absmax=std::max(absmax,std::abs(x));
                float s=std::max(absmax/127.f,1e-8f);
                write(s);
                int8_t q[H];
                for(int k=0;k<H;k++)q[k]=int8_t(std::lround(r.v[k]/s));
                write(q);
            }
        }
        for(float b:bias)write(b);
        out.close();
        if(!out) throw std::runtime_error("Model write failed");
    }
    void load(const std::string& path, int extra=0, uint32_t format=MAGIC){
        std::ifstream in(std::filesystem::u8path(path),std::ios::binary);
        auto read=[&](auto &v){
            if(!in.read(reinterpret_cast<char*>(&v),sizeof(v)))
                throw std::runtime_error("Short model");
        };
        uint32_t magic;int width,n;
        read(magic);read(width);read(n);
        if(magic!=format || width!=H || n<=1 || n>1025) throw std::runtime_error("Bad model header");
        std::vector<int> sizes(n-1);
        for(int& k:sizes) read(k);
        create(sizes,extra);
        for(auto *layer:{&input,&output}){
            for(auto& r:*layer){
                float s;int8_t q[H];
                read(s);read(q);
                if(!(s>=0 && s<100.f)) throw std::runtime_error("Bad model scale");
                for(int k=0;k<H;k++) r.v[k]=s*q[k];
            }
        }
        for(float& b:bias){ read(b); if(!(b>=-100 && b<=100)) throw std::runtime_error("Bad bias"); }
        if(in.peek()!=EOF) throw std::runtime_error("Extra model data");
    }
};
} // namespace
