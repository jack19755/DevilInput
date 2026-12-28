// SPDX-License-Identifier: GPL-3.0-or-later
// Train the encoder to predict a hidden bigram, using only older clauses on
// cross-clause updates. No context ever crosses an input record.
#pragma once
#include "discourse.hpp"
#include <codecvt>
#include <iostream>
#include <locale>
#include <random>
#include <numeric>

using namespace std;
using namespace discourse;
using Converter=wstring_convert<codecvt_utf8_utf16<char16_t>,char16_t>;
struct Optimizer {
    vector<float> sum;
    explicit Optimizer(size_t n):sum(n,.006f){}
    void add(int i,Row& row,const Row& grad,float rate,float x){
        sum[i]+=dot(grad,grad)*x*x/D;
        axpy(row,grad,x*rate/sqrt(sum[i]));
    }
};
inline void backprop(const Bag& bag,const Row& h,Row& grad,float scale,
                     Optimizer& opt,vector<Row>& table,float lr){
    for(int d=0;d<D;d++)grad.x[d]*=scale*(1.f-h.x[d]*h.x[d]);
    for(int i=0;i<bag.n;i++){
        auto p=bag.data[i];
        opt.add(p.id,table[p.id],grad,lr,p.scale);
    }
}
