#include "protocol.h"
#include "stream.pio.h"
#include "hardware/adc.h"
#include "hardware/clocks.h"
#include "hardware/dma.h"
#include "hardware/flash.h"
#include "hardware/sync.h"
#include "hardware/uart.h"
#include "hardware/watchdog.h"
#include "pico/rand.h"
#include "pico/stdlib.h"
#include <stdio.h>
#include <string.h>

enum { DATA=2, CLK=3, LE=4, EDGE=5, SENSE=6, BLANK=7, DRIVE=8, BNC=9,
       GAIN=11, KEYS=15, ROLE=19, PG=24, CELL=26 };
enum { INVALID, SOLO, LEADER, FOLLOWER };
enum { OPTICAL, MARKERS, LANES };
static const uint32_t version = 0x4f530101;
static settings_t cfg = {.profile=2, .bank=RED, .board=1, .gain=10,
    .period_us=10000, .output={TIMECODE,SWEEP}, .autostart=1};
typedef struct { uint32_t version; settings_t settings; uint16_t crc; } record_t;
#define STORAGE (PICO_FLASH_SIZE_BYTES - FLASH_SECTOR_SIZE)

static bool valid(const settings_t *c) {
    return c->board>=1 && c->board<=3 && c->bank>=1 && c->bank<=STAGGER &&
        c->gain<16 && c->profile<5 && !(c->profile==0 && c->bank==STAGGER) &&
        c->output[0]<=OFF && c->output[1]<=OFF && c->invert<=3 &&
        c->mode<=PULSE_CAL && c->led<76 && c->autostart<=1 &&
        c->period_us>=20 && c->period_us<=100000000 && c->period_us%10==0;
}
static void load(void) {
    const record_t *p=(const record_t *)(XIP_BASE+STORAGE);
    if (p->version==version && p->crc==crc16(p,offsetof(record_t,crc)) &&
        valid(&p->settings)) cfg=p->settings;
}
static void save(void) {
    union { uint8_t bytes[FLASH_PAGE_SIZE]; record_t r; } image={0};
    image.r.version=version;
    image.r.settings=cfg;
    image.r.crc=crc16(image.bytes,offsetof(record_t,crc));
    uint32_t irq=save_and_disable_interrupts();
    flash_range_erase(STORAGE,FLASH_SECTOR_SIZE);
    flash_range_program(STORAGE,image.bytes,sizeof image);
    restore_interrupts(irq);
}

// Scan all six possible contact pairs with open-drain GPIOs. A missing
// or shorted slider must not select standalone operation.
static int sense_role(void) {
    unsigned result=0;
    for (int i=0;i<3;i++) {
        gpio_set_dir(ROLE+i,true);
        busy_wait_us_32(5);
        for (int j=i+1;j<4;j++)
            if (!gpio_get(ROLE+j)) result|=1u<<(4*i+j);
        gpio_set_dir(ROLE+i,false);
        busy_wait_us_32(5);
    }
    switch (result) {
    case 1<<1: case 1<<2: return SOLO;  // 1-2 or 1-3 depending on common
    case 1<<6: return LEADER;
    case 1<<7: case 1<<11: return FOLLOWER;
    default: return INVALID;
    }
}

static int role, off[LANES], channel[LANES][2];
static bool running, requested, locked;
static uint64_t run;
static uint32_t epoch, previous_edge, deadline, faults, sequence;
static uint32_t led[2][4000], dout[2][64];
static uint32_t words_per_epoch, quantum, next_bank, next_epoch;
static uint8_t profile;
static bool stagger;
static volatile uint32_t last_edge, edge_count;
static volatile bool timing_fault;
static void edge_isr(uint pin, uint32_t events) {
    (void)pin; (void)events;
    uint32_t t=time_us_32();
    if (edge_count && (t-last_edge<9980 || t-last_edge>10020)) {
        gpio_put(BLANK,1);
        timing_fault=true;
    }
    last_edge=t;
    ++edge_count;
}
static void output(uint pin, bool on) {
    gpio_init(pin);
    gpio_put(pin,on);
    gpio_set_dir(pin,true);
}
static void blank(void) {
    gpio_put(BLANK,1);
    gpio_put(DRIVE,0);
    gpio_set_irq_enabled(EDGE,GPIO_IRQ_EDGE_RISE,false);
    gpio_set_irq_enabled(SENSE,GPIO_IRQ_EDGE_RISE,false);
    pio_set_sm_mask_enabled(pio0,3,false);
    for (int i=0;i<LANES;i++) {
        for (int j=0;j<2;j++) {
            dma_channel_abort(channel[i][j]);
            dma_hw->ints0 = 1u<<channel[i][j];
        }
        pio_sm_clear_fifos(pio0,i);
    }
    for (int i=0;i<2;i++) output(BNC+i,false);
    output(EDGE,false);
    locked=running=false;
}
static void fault(void) {
    blank();
    faults++;
    if (role!=FOLLOWER) requested=false;
}

static void fill(unsigned bank, uint32_t frame) {
    settings_t c=cfg;
    c.profile=profile;
    bool ir_only=stagger && c.bank==IR;
    if (stagger && c.bank!=RED) c.bank=STAGGER;
    if (!stagger && c.bank==STAGGER) c.bank=BOTH;
    if (role==FOLLOWER) c.mode=NORMAL;
    markers(&c,run,frame,dout[bank]);
    uint32_t *p=led[bank];
    uint32_t count=10000/quantum;
    uint32_t tick=frame*(10000/slot_us[profile]);
    uint16_t active=pio_encode_nop()|pio_encode_sideset(3,2)|pio_encode_delay(3);
    const bool follower=role==FOLLOWER;
    for (uint32_t j=0;j<count;j++) {
        bool half=stagger && (j&1);
        uint16_t w[5];
        pattern(&c,tick,half,w);
        if (ir_only) {
            w[0]=w[1]=0;
            w[4]&=0xfc0;
        }
        if (!stagger || half) ++tick;
        uint32_t delay=shift_delay(quantum, follower, j==0);
        uint16_t exec=active;
        if (follower) {
            exec=pio_encode_nop();
            if (!j) {
                exec=pio_encode_wait_gpio(true,SENSE);
            }
        } else if (!j) exec |= pio_encode_sideset(3,4);
        *p++=(79u<<25)|(delay<<9);
        *p++=((uint32_t)w[4]<<16)|w[3];
        *p++=((uint32_t)w[2]<<16)|w[1];
        *p++=((uint32_t)w[0]<<16)|exec;
    }
}

static void prime(int lane,int bank) {
    int ch=channel[lane][bank];
    dma_channel_config d=dma_channel_get_default_config(ch);
    channel_config_set_chain_to(&d,channel[lane][bank^1]);
    channel_config_set_dreq(&d,pio_get_dreq(pio0,lane,true));
    channel_config_set_high_priority(&d,true);
    dma_channel_configure(ch,&d,&pio0->txf[lane],
        lane==OPTICAL ? led[bank] : dout[bank],lane==OPTICAL ? words_per_epoch : 64,false);
}
static void start(uint32_t first) {
    blank();
    if (!role || !valid(&cfg) || profile>=5 || (stagger && !profile)) return;
    epoch=first;
    next_bank=0;
    next_epoch=first+2;
    quantum=slot_us[profile]/(stagger ? 2 : 1);
    words_per_epoch=40000/quantum;
    for (int i=0;i<4;i++) {
        gpio_disable_pulls(GAIN+i);
        // The all-on load at full gain can exceed the USB input budget.
        bool limit=cfg.mode==ALL || cfg.mode==AUTO_CAL;
        gpio_set_dir(GAIN+i,!limit && ((cfg.gain>>i)&1));
    }
    bool follower=role==FOLLOWER;
    unsigned pin=follower ? SENSE : EDGE;
    pio_sm_config a=optical_program_get_default_config(off[OPTICAL]);
    sm_config_set_out_pins(&a,DATA,1);
    sm_config_set_sideset_pins(&a,CLK);
    sm_config_set_out_shift(&a,false,true,32);
    sm_config_set_fifo_join(&a,PIO_FIFO_JOIN_TX);
    pio_sm_init(pio0,OPTICAL,off[OPTICAL],&a);
    pio_sm_config b=markers_program_get_default_config(off[MARKERS]);
    sm_config_set_in_pins(&b,pin);
    sm_config_set_out_pins(&b,BNC,2);
    sm_config_set_out_shift(&b,true,true,32);
    sm_config_set_fifo_join(&b,PIO_FIFO_JOIN_TX);
    pio_sm_init(pio0,MARKERS,off[MARKERS],&b);
    pio_sm_set_pins_with_mask(pio0,OPTICAL,0,15u<<DATA);
    pio_sm_set_pins_with_mask(pio0,MARKERS,0,3u<<BNC);
    pio_sm_set_consecutive_pindirs(pio0,OPTICAL,DATA,4,true);
    pio_sm_set_consecutive_pindirs(pio0,MARKERS,BNC,2,true);
    for (int i=DATA;i<=EDGE;i++) pio_gpio_init(pio0,i);
    for (int i=BNC;i<BNC+2;i++) pio_gpio_init(pio0,i);
    for (int j=0;j<2;j++) {
        fill(j,first+j);
        for (int i=0;i<LANES;i++) prime(i,j);
    }
    edge_count=previous_edge=0;
    timing_fault=false;
    deadline=time_us_32()+11000;
    if (follower && gpio_get(SENSE)) { fault(); return; }
    gpio_set_irq_enabled_with_callback(pin,GPIO_IRQ_EDGE_RISE,true,edge_isr);
    gpio_put(DRIVE,role==LEADER);
    dma_start_channel_mask((1u<<channel[0][0])|(1u<<channel[1][0]));
    pio0->fdebug=0xffffffff;
    pio_enable_sm_mask_in_sync(pio0,3);
    running=true;
}

static uint8_t rx[16];
static unsigned used, streak;
static uint64_t candidate;
static uint32_t previous_packet;
static uint8_t candidate_mode;
static void receive(void) {
    uint8_t byte=uart_getc(uart0);
    if (!used && byte!=0x4f) return;
    rx[used++]=byte;
    if (used<16) return;
    used=0;
    uint16_t check=crc16(rx,14);
    uint8_t mode=rx[1]&15;
    if ((rx[1]>>4)!=1 || (mode&7)>=5 || mode==8 ||
        rx[14]!=(check>>8) || rx[15]!=(check&255)) {
        streak=0;
        if (running) fault();
        return;
    }
    uint64_t token;
    uint32_t n, now=time_us_32();
    memcpy(&token,rx+2,8);
    memcpy(&n,rx+10,4);
    if (!token) return;
    bool continuous=token==candidate && candidate_mode==mode && n==sequence+1 &&
        now-previous_packet>=9500 && now-previous_packet<=10500;
    candidate=token;
    candidate_mode=mode;
    sequence=n;
    previous_packet=now;
    streak=continuous ? streak+1 : 1;
    if (running) {
        if (!continuous || n!=epoch+1 || token!=run) fault();
    } else if (requested && streak>=3) {
        run=token;
        profile=mode&7;
        stagger=mode&8;
        start(n);
        streak=0;

    }
}
static void service(void) {
    if (!running) return;
    uint32_t edges=edge_count;
    uint32_t now=time_us_32();
    if (edges!=edge_count) return;
    if (timing_fault || (int32_t)(now-deadline)>0 ||
        (pio0->fdebug & (3u<<PIO_FDEBUG_TXSTALL_LSB))) {
        fault();
        return;
    }
    if (edges!=previous_edge) {
        if (edges!=previous_edge+1) { fault(); return; }
        if (previous_edge) epoch++;
        previous_edge=edges;
        if (role==FOLLOWER && (sequence!=epoch || now-previous_packet>10500 ||
                                now-previous_packet<9000)) {
            fault();
            return;
        }
        deadline=last_edge+10080;
        locked=true;
        gpio_put(BLANK,0);
        if (role==LEADER) {
            uint8_t bytes[16];
            packet(bytes,run,epoch+1,profile|(stagger?8:0),false);
            uart_write_blocking(uart0,bytes,16);
        }
    }
    if (role==FOLLOWER && locked && now-last_edge>8000 && sequence!=epoch+1) {
        fault();
        return;
    }
    if (!dma_channel_is_busy(channel[0][next_bank]) &&
        !dma_channel_is_busy(channel[1][next_bank])) {
        if (!dma_channel_is_busy(channel[0][next_bank^1]) ||
            !dma_channel_is_busy(channel[1][next_bank^1])) { fault(); return; }
        fill(next_bank,next_epoch++);
        for (int i=0;i<LANES;i++) prime(i,next_bank);
        next_bank^=1;
    }
}
static void begin_run(void) {
    requested=true;
    streak=used=0;
    if (role==FOLLOWER || role==INVALID) return;
    if (role==LEADER && cfg.mode!=NORMAL) {
        requested=false;
        return;
    }
    do { run=get_rand_64(); } while (!run);
    profile=cfg.profile;
    stagger=cfg.bank==STAGGER;
    start(0);
}
static void stop(void) {
    requested=false;
    blank();
}
static void command(char *s) {
    if (!strcmp(s,"status") || !strcmp(s,"test")) {
        // 150k / 100k divider on SW1 output, nominal 3.35 V ADC reference.
        uint16_t mv=(uint32_t)adc_read()*8375/4096;
        printf("B 0.2 role=%d run=%08lx%08lx epoch=%lu active=%d lock=%d faults=%lu "
               "profile=%u bank=%u id=%u gain=%u sys_mV=%u usb=%d crc=%04x\n",
               role,(unsigned long)(run>>32),(unsigned long)run,(unsigned long)epoch,
               running,locked,(unsigned long)faults,running?profile:cfg.profile,cfg.bank,cfg.board,
               cfg.gain,mv,!gpio_get(PG),crc16("123456789",9));
        return;
    }
    if (!strcmp(s,"stop")) stop();
    else if (!strcmp(s,"start") && !running && role) {
        if (cfg.mode!=NORMAL && role!=SOLO) goto bad;
        begin_run();
    }
    else if (!strcmp(s,"save") && !requested && !running) save();
    else {
        unsigned v;
        char key[16],extra;
        if (running || requested || sscanf(s,"%15s %u %c",key,&v,&extra)!=2 ||
            (v>255 && strcmp(key,"period"))) goto bad;
        settings_t c=cfg;
        if (!strcmp(key,"profile")) c.profile=v;
        else if (!strcmp(key,"bank")) c.bank=v;
        else if (!strcmp(key,"board")) c.board=v;
        else if (!strcmp(key,"gain")) c.gain=v;
        else if (!strcmp(key,"mode")) c.mode=v;
        else if (!strcmp(key,"led")) c.led=v;
        else if (!strcmp(key,"out1")) c.output[0]=v;
        else if (!strcmp(key,"out2")) c.output[1]=v;
        else if (!strcmp(key,"invert")) c.invert=v;
        else if (!strcmp(key,"period")) c.period_us=v;
        else if (!strcmp(key,"auto")) c.autostart=v;
        else goto bad;
        if (!valid(&c)) goto bad;
        cfg=c;
    }
    puts("OK");
    return;
bad:
    puts("ERR stop before editing, check role and range");
}
static void console(void) {
    static char line[48];
    static unsigned n;
    int ch=getchar_timeout_us(0);
    if (ch<0) return;
    if (ch=='\r' || ch=='\n') {
        if (n>0 && n<sizeof line) { line[n]=0; command(line); }
        n=0;
    } else if (n<sizeof line) line[n++]=ch;
}
static void controls(void) {
    static unsigned last,stable,samples;
    unsigned keys=(~gpio_get_all()>>KEYS)&15;
    int current=sense_role();
    if (current!=role) {
        stop();
        role=current;
        used=streak=0;
    }
    if (keys!=last) { last=keys; samples=0; }
    if (samples>=3 || ++samples!=3) return;
    unsigned pressed=keys&~stable;
    stable=keys;
    if (pressed&1) {
        if (requested) stop(); else begin_run();
    } else if (pressed && !running && !requested) {
        if (pressed&2) cfg.bank=cfg.bank%3+1;
        if (pressed&4) cfg.gain=cfg.gain==0 ? 10 : 15;
        if (pressed&8) cfg.gain=cfg.gain==15 ? 10 : 0;
    }
}
int main(void) {
    output(BLANK,true);
    output(DRIVE,false);
    set_sys_clock_khz(80000,true);
    stdio_init_all();
    uart_init(uart0,1000000);
    gpio_set_function(0,GPIO_FUNC_UART);
    gpio_set_function(1,GPIO_FUNC_UART);
    gpio_pull_up(1);
    gpio_init(SENSE);
    gpio_init(PG);
    gpio_pull_up(PG);
    adc_init();
    adc_gpio_init(CELL);
    adc_select_input(0);
    for (int i=GAIN;i<ROLE+4;i++) {
        gpio_init(i);
        gpio_put(i,false);
        if (i>=KEYS) gpio_pull_up(i);
        else gpio_disable_pulls(i);
    }
    off[0]=pio_add_program(pio0,&optical_program);
    off[1]=pio_add_program(pio0,&markers_program);
    for (int i=0;i<LANES;i++)
        for (int j=0;j<2;j++) channel[i][j]=dma_claim_unused_channel(true);
    blank();
    load();
    role=sense_role();
    sleep_ms(25);
    if (sense_role()!=role) role=INVALID;
    watchdog_enable(250,true);
    if (role && cfg.autostart && !watchdog_caused_reboot()) begin_run();
    uint32_t last_scan=0;
    while (true) {
        watchdog_update();
        service();
        if (uart_is_readable(uart0)) {
            if (role==FOLLOWER) receive();
            else (void)uart_getc(uart0);
        }
        console();
        if (time_us_32()-last_scan>=10000) {
            controls();
            last_scan=time_us_32();
        }
    }
}
