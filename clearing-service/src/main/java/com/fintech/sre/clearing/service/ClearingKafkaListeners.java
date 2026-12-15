package com.fintech.sre.clearing.service;

import lombok.RequiredArgsConstructor;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

@Component
@RequiredArgsConstructor
public class ClearingKafkaListeners {

    private final ClearingService clearingService;

    @KafkaListener(topics = "clearing.outbound", groupId = "${spring.kafka.consumer.group-id:clearing-service-group}")
    public void onClearingOutbound(ConsumerRecord<String, String> record) {
        clearingService.processOutboundEvent(record.key(), record.value());
    }

    @KafkaListener(topics = "clearing.dlq", groupId = "${spring.kafka.consumer.group-id:clearing-service-group}-dlq")
    public void onClearingDlq(ConsumerRecord<String, String> record) {
        clearingService.recordDlqMessage(
                record.partition(),
                record.offset(),
                record.key(),
                record.value(),
                "Routed to clearing.dlq"
        );
    }
}
