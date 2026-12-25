package utils

import (
	"bytes"
	"encoding/json"
	"nats-executor/logger"
	"strings"
	"time"
)

type EventPublisher interface {
	Publish(subject string, data []byte) error
}

type StreamEvent struct {
	ExecutionID string `json:"execution_id"`
	Stream      string `json:"stream"`
	Line        string `json:"line"`
	Timestamp   string `json:"timestamp"`
}

type StreamLogWriter struct {
	source      string
	publisher   EventPublisher
	topic       string
	executionID string
	stream      string
	buffer      bytes.Buffer
}

func NewStreamLogWriter(source string, publisher EventPublisher, topic, executionID, stream string) *StreamLogWriter {
	return &StreamLogWriter{source: source, publisher: publisher, topic: topic, executionID: executionID, stream: stream}
}

// Write 仅扫描本次写入的字节。跨分片的半行保留至换行或 Flush。
func (w *StreamLogWriter) Write(p []byte) (int, error) {
	size := len(p)
	for len(p) > 0 {
		part, rest, complete := bytes.Cut(p, []byte{'\n'})
		w.buffer.Write(part)
		if complete {
			w.Flush()
		}
		p = rest
	}
	return size, nil
}

func (w *StreamLogWriter) Flush() {
	if w.buffer.Len() == 0 {
		return
	}
	w.publish(strings.TrimRight(w.buffer.String(), "\r\n"))
	w.buffer.Reset()
}

func (w *StreamLogWriter) publish(line string) {
	if w.publisher == nil || w.topic == "" || line == "" {
		return
	}
	payload, err := json.Marshal(StreamEvent{
		ExecutionID: w.executionID,
		Stream:      w.stream,
		Line:        line,
		Timestamp:   time.Now().UTC().Format(time.RFC3339),
	})
	if err != nil {
		logger.Warnf("[%s Execute] stream marshal failed: %v", w.source, err)
		return
	}
	if err := w.publisher.Publish(w.topic, payload); err != nil {
		logger.Warnf("[%s Execute] stream publish failed: %v", w.source, err)
	}
}
