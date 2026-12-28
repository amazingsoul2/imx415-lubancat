/* SPDX-License-Identifier: GPL-2.0 */
/* Timed V4L2 MMAP capture with sparse NV12 checks and durable frame records. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define WIDTH 3840U
#define HEIGHT 2160U
#define BUFFER_COUNT 6U
#define NS_PER_SEC UINT64_C(1000000000)

struct mapping {
    uint8_t *address;
    size_t length;
};

struct image_sample {
    unsigned int y_min, y_max, uv_min, uv_max;
    uint64_t hash;
};

struct statistics {
    uint64_t frames, drops, startup_jumps, sequence_errors, buffer_errors;
    uint64_t black, neutral, repeats, samples;
    uint64_t first_ns, last_ns, previous_dequeue_ns, max_gap_ns;
    uint64_t first_driver_us, last_driver_us;
    uint32_t previous_sequence;
    struct image_sample image;
};

static volatile sig_atomic_t stopping;

static void on_signal(int signum)
{
    (void)signum;
    stopping = 1;
}

static uint64_t monotonic_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) < 0) {
        perror("clock_gettime");
        exit(EXIT_FAILURE);
    }
    return (uint64_t)ts.tv_sec * NS_PER_SEC + (uint64_t)ts.tv_nsec;
}

static int xioctl(int fd, unsigned long request, void *argument)
{
    int result;
    do {
        result = ioctl(fd, request, argument);
    } while (result < 0 && errno == EINTR);
    return result;
}

static int durable(FILE *file)
{
    if (fflush(file) != 0 || fsync(fileno(file)) != 0) {
        perror("flush frame log");
        return -1;
    }
    return 0;
}

static void sample_value(unsigned int value, unsigned int *min, unsigned int *max,
                         uint64_t *hash)
{
    if (value < *min) *min = value;
    if (value > *max) *max = value;
    *hash = (*hash ^ value) * UINT64_C(1099511628211);
}

static struct image_sample sample_nv12(const uint8_t *data, unsigned int stride)
{
    struct image_sample s = {255, 0, 255, 0, UINT64_C(14695981039346656037)};
    const uint8_t *uv = data + (size_t)stride * HEIGHT;

    /* Both chroma components are included. Skip stride padding. */
    for (unsigned int y = 0; y < HEIGHT; y += 8)
        for (unsigned int x = 0; x < WIDTH; x += 8)
            sample_value(data[(size_t)y * stride + x], &s.y_min, &s.y_max, &s.hash);
    for (unsigned int y = 0; y < HEIGHT / 2; y += 8) {
        for (unsigned int x = 0; x < WIDTH; x += 8) {
            sample_value(uv[(size_t)y * stride + x], &s.uv_min, &s.uv_max, &s.hash);
            sample_value(uv[(size_t)y * stride + x + 1], &s.uv_min, &s.uv_max, &s.hash);
        }
    }
    return s;
}

static void record_sequence(struct statistics *s, uint32_t sequence, uint64_t now)
{
    if (s->frames != 0) {
        uint32_t delta = sequence - s->previous_sequence;
        if (delta != 1) {
            if (now - s->first_ns < NS_PER_SEC)
                s->startup_jumps++;
            else if (delta > 1 && delta < UINT32_C(0x80000000))
                s->drops += delta - 1;
            else
                s->sequence_errors++;
        }
        uint64_t gap = now - s->previous_dequeue_ns;
        if (gap > s->max_gap_ns) s->max_gap_ns = gap;
    } else {
        s->first_ns = now;
    }
    s->previous_sequence = sequence;
    s->previous_dequeue_ns = now;
    s->last_ns = now;
    s->frames++;
}

static void progress(const struct statistics *s)
{
    double elapsed = (double)(s->last_ns - s->first_ns) / NS_PER_SEC;
    double fps = elapsed > 0 ? (s->frames - 1) / elapsed : 0;
    double driver_fps = s->last_driver_us > s->first_driver_us ?
        (s->frames - 1) * 1e6 / (s->last_driver_us - s->first_driver_us) : 0;
    printf("cam elapsed=%.3f frames=%" PRIu64 " fps=%.3f driver_fps=%.3f startup_jumps=%" PRIu64
           " drops=%" PRIu64 " sequence_errors=%" PRIu64 " buffer_errors=%" PRIu64
           " maxgap_ms=%.3f samples=%" PRIu64 " black=%" PRIu64 " neutral=%" PRIu64
           " repeats=%" PRIu64 " Y=%u-%u UV=%u-%u\n",
           elapsed, s->frames, fps, driver_fps, s->startup_jumps, s->drops, s->sequence_errors,
           s->buffer_errors, s->max_gap_ns / 1e6, s->samples, s->black, s->neutral,
           s->repeats, s->image.y_min, s->image.y_max, s->image.uv_min, s->image.uv_max);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "Usage: %s DEVICE DURATION_SECONDS FRAME_LOG\n", argv[0]);
        return 2;
    }
    char *end;
    errno = 0;
    unsigned long duration = strtoul(argv[2], &end, 10);
    if (errno || *end || duration == 0 || duration > 86400) return 2;

    struct sigaction handler = {.sa_handler = on_signal};
    sigemptyset(&handler.sa_mask);
    sigaction(SIGINT, &handler, NULL);
    sigaction(SIGTERM, &handler, NULL);

    FILE *frames = fopen(argv[3], "wx");
    if (!frames) { perror("open frame log"); return 1; }
    fprintf(frames, "frame,sequence,driver_timestamp_us,dequeue_monotonic_ns,bytesused,flags\n");
    if (durable(frames) < 0) { fclose(frames); return 1; }
    int fd = open(argv[1], O_RDWR | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) { perror("open video"); fclose(frames); return 1; }

    int result = 1;
    bool streaming = false;
    enum v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    struct v4l2_format format = {.type = type};
    struct mapping maps[BUFFER_COUNT] = {0};
    struct statistics stats = {0};

    if (xioctl(fd, VIDIOC_G_FMT, &format) < 0) {
        perror("VIDIOC_G_FMT");
        goto cleanup;
    }
    const struct v4l2_pix_format_mplane *pix = &format.fmt.pix_mp;
    unsigned int stride = pix->plane_fmt[0].bytesperline;
    size_t required = (size_t)stride * HEIGHT * 3 / 2;
    if (pix->width != WIDTH || pix->height != HEIGHT || pix->pixelformat != V4L2_PIX_FMT_NV12 ||
        pix->num_planes != 1 || stride < WIDTH || pix->plane_fmt[0].sizeimage < required) {
        fprintf(stderr, "Expected 3840x2160 single-plane NV12, negotiated format differs\n");
        goto cleanup;
    }

    struct v4l2_requestbuffers request = {.count = BUFFER_COUNT, .type = type, .memory = V4L2_MEMORY_MMAP};
    if (xioctl(fd, VIDIOC_REQBUFS, &request) < 0) { perror("VIDIOC_REQBUFS"); goto cleanup; }
    if (request.count < 4 || request.count > BUFFER_COUNT) {
        fprintf(stderr, "Unexpected MMAP buffer count %u\n", request.count);
        goto cleanup;
    }
    for (unsigned int i = 0; i < request.count; i++) {
        struct v4l2_plane plane = {0};
        struct v4l2_buffer buffer = {.type = type, .memory = V4L2_MEMORY_MMAP,
                                     .index = i, .length = 1, .m.planes = &plane};
        if (xioctl(fd, VIDIOC_QUERYBUF, &buffer) < 0) { perror("VIDIOC_QUERYBUF"); goto cleanup; }
        if (plane.length < required) { fprintf(stderr, "Buffer too small\n"); goto cleanup; }
        maps[i].length = plane.length;
        maps[i].address = mmap(NULL, plane.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, plane.m.mem_offset);
        if (maps[i].address == MAP_FAILED) { perror("mmap"); goto cleanup; }
        if (xioctl(fd, VIDIOC_QBUF, &buffer) < 0) { perror("VIDIOC_QBUF"); goto cleanup; }
    }
    if (stopping) goto cleanup;
    if (xioctl(fd, VIDIOC_STREAMON, &type) < 0) { perror("VIDIOC_STREAMON"); goto cleanup; }
    streaming = true;
    puts("cam STREAMON OK");
    fflush(stdout);

    uint64_t next_report = 0;
    while (!stopping) {
        struct pollfd poll_fd = {.fd = fd, .events = POLLIN | POLLPRI};
        int ready = poll(&poll_fd, 1, 2000);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0 || (poll_fd.revents & (POLLERR | POLLHUP | POLLNVAL))) {
            fprintf(stderr, "Capture poll failure: ready=%d flags=%#x\n", ready, poll_fd.revents);
            goto cleanup;
        }
        struct v4l2_plane plane = {0};
        struct v4l2_buffer buffer = {.type = type, .memory = V4L2_MEMORY_MMAP,
                                     .length = 1, .m.planes = &plane};
        if (xioctl(fd, VIDIOC_DQBUF, &buffer) < 0) {
            if (errno == EAGAIN) continue;
            perror("VIDIOC_DQBUF"); goto cleanup;
        }
        uint64_t now = monotonic_ns();
        if (buffer.index >= request.count) { fprintf(stderr, "Invalid buffer index\n"); goto cleanup; }
        bool valid = !(buffer.flags & V4L2_BUF_FLAG_ERROR) && plane.bytesused >= plane.data_offset &&
                     (size_t)plane.bytesused <= maps[buffer.index].length &&
                     (size_t)plane.bytesused - plane.data_offset >= required;
        record_sequence(&stats, buffer.sequence, now);
        if (!valid) stats.buffer_errors++;
        uint64_t driver_us = (uint64_t)buffer.timestamp.tv_sec * 1000000 + buffer.timestamp.tv_usec;
        if (stats.frames == 1) stats.first_driver_us = driver_us;
        stats.last_driver_us = driver_us;
        if (fprintf(frames, "%" PRIu64 ",%u,%" PRIu64 ",%" PRIu64 ",%u,%#x\n",
                    stats.frames, buffer.sequence, driver_us, now, plane.bytesused, buffer.flags) < 0) {
            perror("write frame log"); goto cleanup;
        }
        if (valid && now >= next_report) {
            struct image_sample sample = sample_nv12(maps[buffer.index].address + plane.data_offset, stride);
            if (stats.samples && sample.hash == stats.image.hash) stats.repeats++;
            if (sample.y_max <= 16 && sample.uv_min == 128 && sample.uv_max == 128) stats.black++;
            if (sample.uv_min == 128 && sample.uv_max == 128) stats.neutral++;
            stats.image = sample;
            stats.samples++;
        }
        if (xioctl(fd, VIDIOC_QBUF, &buffer) < 0) { perror("VIDIOC_QBUF"); goto cleanup; }
        if (now >= next_report || now - stats.first_ns >= duration * NS_PER_SEC) {
            /* The supervisor fsyncs this file independently of frame dequeue. */
            if (fflush(frames) != 0) { perror("flush frame log"); goto cleanup; }
            progress(&stats);
            next_report = now + NS_PER_SEC;
        }
        if (now - stats.first_ns >= duration * NS_PER_SEC) { result = 0; break; }
    }

cleanup:
    if (streaming) {
        if (xioctl(fd, VIDIOC_STREAMOFF, &type) < 0) { perror("VIDIOC_STREAMOFF"); result = 1; }
        else { puts("cam STREAMOFF OK"); fflush(stdout); }
    }
    for (unsigned int i = 0; i < BUFFER_COUNT; i++)
        if (maps[i].address && maps[i].address != MAP_FAILED) munmap(maps[i].address, maps[i].length);
    close(fd);
    if (durable(frames) < 0) result = 1;
    fclose(frames);
    if (stats.frames) progress(&stats);
    printf("cam exit=%d interrupted=%d\n", result, (int)stopping);
    fflush(stdout);
    return result;
}
