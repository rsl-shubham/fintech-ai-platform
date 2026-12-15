package com.fintech.sre.ledger.repository;

import com.fintech.sre.ledger.domain.Account;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;
import java.util.UUID;

public interface AccountRepository extends JpaRepository<Account, UUID> {

    Optional<Account> findByAccountCode(String accountCode);
}
