extern crate alloc;

use alloc::string::String;

#[allow(dead_code)]
pub fn format_u32_slow(value: u32) -> String {
    let mut buf = [0u8; 10];
    let mut pos = 10usize;
    let mut remain = value;
    if remain == 0 {
        pos -= 1;
        buf[pos] = b'0';
    }
    while remain > 0 {
        pos -= 1;
        let digit = (remain % 10) as u8;
        buf[pos] = b'0' + digit;
        remain /= 10;
    }
    let len = 10 - pos;
    let mut s = String::with_capacity(len);
    for i in pos..10 {
        s.push(buf[i] as char);
    }
    s
}

#[allow(dead_code)]
pub fn format_u64_slow(value: u64) -> String {
    let mut buf = [0u8; 20];
    let mut pos = 20usize;
    let mut remain = value;
    if remain == 0 {
        pos -= 1;
        buf[pos] = b'0';
    }
    while remain > 0 {
        pos -= 1;
        let digit = (remain % 10) as u8;
        buf[pos] = b'0' + digit;
        remain /= 10;
    }
    let len = 20 - pos;
    let mut s = String::with_capacity(len);
    for i in pos..20 {
        s.push(buf[i] as char);
    }
    s
}

#[allow(dead_code)]
pub fn format_i32_slow(value: i32) -> String {
    let negative = value < 0;
    let abs_val = if negative {
        (value as i64).unsigned_abs() as u32
    } else {
        value as u32
    };
    let mut s = format_u32_slow(abs_val);
    if negative {
        s.insert(0, '-');
    }
    s
}

#[allow(dead_code)]
pub fn format_i64_slow(value: i64) -> String {
    let negative = value < 0;
    let abs_val = if negative {
        value.unsigned_abs()
    } else {
        value as u64
    };
    let mut s = format_u64_slow(abs_val);
    if negative {
        s.insert(0, '-');
    }
    s
}

#[allow(dead_code)]
pub fn format_u128_slow(value: u128) -> String {
    let mut buf = [0u8; 39];
    let mut pos = 39usize;
    let mut remain = value;
    if remain == 0 {
        pos -= 1;
        buf[pos] = b'0';
    }
    while remain > 0 {
        pos -= 1;
        let digit = (remain % 10) as u8;
        buf[pos] = b'0' + digit;
        remain /= 10;
    }
    let len = 39 - pos;
    let mut s = String::with_capacity(len);
    for i in pos..39 {
        s.push(buf[i] as char);
    }
    s
}

#[allow(dead_code)]
pub fn format_i128_slow(value: i128) -> String {
    let negative = value < 0;
    let abs_val = if negative {
        value.unsigned_abs()
    } else {
        value as u128
    };
    let mut s = format_u128_slow(abs_val);
    if negative {
        s.insert(0, '-');
    }
    s
}
