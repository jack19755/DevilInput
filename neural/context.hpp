// SPDX-License-Identifier: GPL-3.0-or-later
// Bidirectional masked-character classifier for one verified pinyin sequence.
#pragma once
#include "net.hpp"

namespace contextual {
using namespace hsmw;
constexpr int HASH=32768, WINDOW=10, EXTRA=MAXVOCAB+4*1024+HASH;
constexpr uint32_t FORMAT=0x36314d48;
struct Evidence {
    int rows[40]{};
    float weights[40]{};
    int n=0;
    void add(int row,float weight){ rows[n]=row;weights[n++]=weight; }
};
struct Disambiguator:Net {
    // No target Hanzi in any feature, even when scoring an existing candidate.
    // Context outside the current composition can occur only on the left.
    Evidence evidence(const Token* pos, const Token* py, uint32_t mask=0)const{
        Evidence e;
        const int syll=4*vocab, topic=syll+7*groups, pairs=topic+vocab;
        e.add(syll+py[0],1.f);
        for(int side=0;side<2;++side){
            int d=side==0?-1:1;
            for(int j=1;j<=3;++j){
                int p=py[d*j];
                if(p || j==1)e.add(syll+(3*side+j)*groups+p,j==1?.95f:j==2?.68f:.48f);
            }
            // A pinyin pair can provide a word cue even when both characters
            // are still unknown or the initial decoding is wrong.
            if(py[d] && py[d*2]){
                uint32_t key=unsigned(py[d])*523u+py[d*2];
                e.add(pairs+side*(HASH/2)+((key*2654435761u)>>18),.55f);
            }
            for(int j=1;j<=WINDOW;j++){
                Token t=pos[j*d];
                if(!t || (mask&(1u<<(side*WINDOW+j-1))))continue;
                if(j<=2)e.add((side*2+j-1)*vocab+t,j==1?1.08f:.72f);
                else e.add(topic+t,j<=4?.42f:j<=6?.23f:.15f);
            }
        }
        return e;
    }
    void activate(const Evidence& e,Row& h)const{
        if(!packed.empty())addPacked(h,packed,e.rows,e.weights,e.n);
        else for(int j=0;j<e.n;j++){
            const Row& r=input[e.rows[j]];
            for(int k=0;k<H;k++)h.v[k]+=e.weights[j]*r.v[k];
        }
        for(float& x:h.v)x=std::tanh(x);
    }
};
} // namespace contextual
