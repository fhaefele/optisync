#include "protocol.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    uint8_t bytes[16], vector[] = {0x53,0x31,0xef,0xcd,0xab,0x89,0x67,0x45,
        0x23,0x01,0x78,0x56,0x34,0x12,0x6f,0x18};
    assert(crc16("123456789",9)==0x29b1);
    packet(bytes,0x0123456789abcdefull,0x12345678,2,true);
    assert(!memcmp(bytes,vector,16));
    settings_t c={.profile=2,.board=3,.bank=BOTH,.output={TIMECODE,SWEEP},.period_us=10000};
    uint16_t w[5];
    for (unsigned i=0;i<1048577;i++) {
        pattern(&c,i,false,w);
        unsigned n=(i/16)%65536;
        assert(w[0]==(n^(n/2)) && w[1]==(1u<<(i%16)));
        assert(w[2]==w[0] && w[3]==w[1] && w[4]==4095);
    }
    c.bank=STAGGER;
    pattern(&c,16,false,w);
    assert(w[3]==0x8000 && w[1]==1 && w[2]==0);
    pattern(&c,16,true,w);
    assert(w[3]==1 && w[2]==1);
    c.bank=IR;
    for (unsigned mode=0;mode<=PULSE_CAL;mode++) {
        c.mode=mode;
        pattern(&c,55,false,w);
        assert(!w[0] && !w[1] && !(w[4]&63));
    }
    c.mode=PULSE_CAL;
    c.bank=BOTH;
    for (unsigned i=0;i<16;++i) {
        pattern(&c,i,false,w);
        assert(w[0]==0xffff && w[2]==0xffff && w[4]==4095);
        assert(w[1]==(1u<<i) && w[3]==w[1]);
    }
    for (unsigned profile=0;profile<5;++profile) {
        for (unsigned step=1;step<=(profile ? 2u : 1u);++step) {
            unsigned q=slot_us[profile]/step;
            assert(!(10000%q) && 40000/q<=4000);
            for (unsigned follower=0;follower<=1;++follower) {
                unsigned epoch=0;
                for (unsigned j=0;j<10000/q;++j) {
                    unsigned delay=shift_delay(q,follower,j==0);
                    assert(delay<=65535);
                    // Header, 80 rising/falling cycles, Y loop, OUT EXEC,
                    // injected NOP or WAIT, trailing latch.
                    epoch+=3+80*8+delay+1+1+(follower ? 1:4)+4;
                }
                assert(epoch==(follower ? 799890u : 800000u));
            }
        }
    }
    for (unsigned n=0;n<12;n++) {
        uint32_t samples[64];
        markers(&c,0x123456789abcdefull,n,samples);
        assert(samples[0]==999);
        for (unsigned i=0;i<1000;i++) {
            unsigned pair=(samples[1+i/16]>>(2*(i%16)))&3;
            assert((pair>>1)==((1000*n+i)%160==0));
            putchar(pair&1);
        }
    }
}
