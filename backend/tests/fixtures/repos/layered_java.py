"""Fixture repo ``layered-java`` (Abschnitt 18.1): Spring-like shop.

Built-in properties (consumers rely on them; keep line numbers stable – the fixture artifacts reference them):
- module cycle order ↔ payment (OrderService → PaymentService, PaymentService → OrderRepository)
- 2 layer violations: OrderRepository → OrderController, CustomerService → CustomerController
- God class: payment/PaymentService
- LCOM4 = 2: customer/CustomerService (two method groups without shared fields)
- 3 concerns: order/OrderService (persistence via EntityManager, http via RestTemplate, messaging via Kafka)
- entity in a controller signature (D5): OrderController returns ``Order``
- field injection (``@Autowired`` on a field) and ``@Transactional`` on a private method in PaymentService
- ``inventory/api`` used by 4 files (80 %) and bypassed by reporting/ReportService (20 %)
"""

from tests.fixtures.repo_spec import Author, Commit, RepoSpec

ALICE = Author("Alice Example", "alice@example.com")
BOB = Author("Bob Example", "bob@example.com")

P = "src/main/java/de/example/shop"
T = "src/test/java/de/example/shop"

POM = """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>de.example</groupId>
  <artifactId>shop</artifactId>
  <version>1.0.0</version>
  <dependencies>
    <dependency>
      <groupId>org.springframework.boot</groupId>
      <artifactId>spring-boot-starter-web</artifactId>
      <version>3.2.0</version>
    </dependency>
  </dependencies>
</project>
"""

APPLICATION = """package de.example.shop;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class ShopApplication {
    public static void main(String[] args) {
        SpringApplication.run(ShopApplication.class, args);
    }
}
"""

ORDER = """package de.example.shop.order;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;

@Entity
public class Order {
    @Id
    private Long id;
    private String customer;
    private long amountCents;

    public Long getId() {
        return id;
    }

    public long getAmountCents() {
        return amountCents;
    }
}
"""

ORDER_CONTROLLER = """package de.example.shop.order;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/orders")
public class OrderController {
    private final OrderService orderService;

    public OrderController(OrderService orderService) {
        this.orderService = orderService;
    }

    @GetMapping("/{id}")
    public Order getOrder(@PathVariable Long id) {
        return orderService.find(id);
    }
}
"""

ORDER_SERVICE = """package de.example.shop.order;

import de.example.shop.inventory.api.InventoryApi;
import de.example.shop.payment.PaymentService;
import jakarta.persistence.EntityManager;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestTemplate;

@Service
public class OrderService {
    private final EntityManager entityManager;
    private final RestTemplate restTemplate;
    private final KafkaTemplate<String, String> kafka;
    private final PaymentService paymentService;
    private final InventoryApi inventory;

    public OrderService(EntityManager entityManager, RestTemplate restTemplate,
                        KafkaTemplate<String, String> kafka, PaymentService paymentService,
                        InventoryApi inventory) {
        this.entityManager = entityManager;
        this.restTemplate = restTemplate;
        this.kafka = kafka;
        this.paymentService = paymentService;
        this.inventory = inventory;
    }

    public Order find(Long id) {
        return entityManager.find(Order.class, id);
    }

    public void place(Order order) {
        if (!inventory.isAvailable(order.getId())) {
            throw new IllegalStateException("not available");
        }
        restTemplate.postForObject("https://fraud.example.com/check", order, String.class);
        paymentService.charge(order);
        kafka.send("orders.placed", String.valueOf(order.getId()));
    }
}
"""

ORDER_REPOSITORY = """package de.example.shop.order;

import java.util.HashMap;
import java.util.Map;

public class OrderRepository {
    private final Map<Long, Order> orders = new HashMap<>();

    public Order findById(Long id) {
        return orders.get(id);
    }

    public String linkFor(Long id) {
        return OrderController.class.getSimpleName() + "/" + id;
    }
}
"""

PAYMENT = """package de.example.shop.payment;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;

@Entity
public class Payment {
    @Id
    private Long id;
    private long amountCents;
    private String status;
}
"""

PAYMENT_SERVICE = """package de.example.shop.payment;

import de.example.shop.order.Order;
import de.example.shop.order.OrderRepository;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class PaymentService {
    @Autowired
    private OrderRepository orderRepository;

    private long totalCharged;
    private int failures;
    private int retries;
    private String lastError;

    public void charge(Order order) {
        Order stored = orderRepository.findById(order.getId());
        if (stored == null) {
            failures++;
            lastError = "missing order";
            return;
        }
        long amount = stored.getAmountCents();
        if (amount <= 0) {
            failures++;
            lastError = "invalid amount";
        } else if (amount > 1_000_000) {
            retries++;
            book(amount / 2);
            book(amount - amount / 2);
        } else {
            book(amount);
        }
    }

    @Transactional
    private void book(long amount) {
        for (int attempt = 0; attempt < 3; attempt++) {
            if (attempt > 0 && failures > 10) {
                break;
            }
            totalCharged += amount;
            return;
        }
        retries++;
    }

    public long refund(long amount, boolean partial, boolean notify) {
        if (partial && amount > totalCharged) {
            lastError = "refund too large";
            return 0;
        }
        if (notify || amount > 100) {
            retries++;
        }
        totalCharged -= amount;
        return amount;
    }

    public String report() {
        StringBuilder text = new StringBuilder();
        text.append("charged=").append(totalCharged);
        text.append(", failures=").append(failures);
        text.append(", retries=").append(retries);
        if (lastError != null) {
            text.append(", lastError=").append(lastError);
        }
        return text.toString();
    }

    public int score() {
        int value = 0;
        if (failures > 0) {
            value += failures;
        }
        if (retries > 0 && failures > 0) {
            value *= 2;
        }
        return value;
    }
}
"""

PAYMENT_CONTROLLER = """package de.example.shop.payment;

import de.example.shop.inventory.api.InventoryApi;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class PaymentController {
    private final InventoryApi inventory;

    public PaymentController(InventoryApi inventory) {
        this.inventory = inventory;
    }

    @GetMapping("/api/payments/stock")
    public int stock() {
        return inventory.stockLevel();
    }
}
"""

CUSTOMER = """package de.example.shop.customer;

public class Customer {
    private String name;
    private String email;

    public String getName() {
        return name;
    }
}
"""

CUSTOMER_CONTROLLER = """package de.example.shop.customer;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class CustomerController {
    @GetMapping("/api/customers/count")
    public int count() {
        return 0;
    }
}
"""

CUSTOMER_SERVICE = """package de.example.shop.customer;

import de.example.shop.inventory.api.InventoryApi;
import org.springframework.stereotype.Service;

@Service
public class CustomerService {
    private final InventoryApi inventory;
    private int loyaltyPoints;
    private String newsletterAddress;

    public CustomerService(InventoryApi inventory) {
        this.inventory = inventory;
    }

    public void addPoints(int points) {
        loyaltyPoints += points;
    }

    public int points() {
        return loyaltyPoints;
    }

    public void subscribe(String address) {
        newsletterAddress = address;
    }

    public String endpoint() {
        return CustomerController.class.getSimpleName() + ":" + newsletterAddress;
    }
}
"""

INVENTORY_API = """package de.example.shop.inventory.api;

public interface InventoryApi {
    boolean isAvailable(Long productId);

    int stockLevel();
}
"""

STOCK_REPOSITORY = """package de.example.shop.inventory.internal;

public class StockRepository {
    private int level = 42;

    public int level() {
        return level;
    }
}
"""

INVENTORY_SERVICE = """package de.example.shop.inventory.internal;

import de.example.shop.inventory.api.InventoryApi;
import org.springframework.stereotype.Service;

@Service
public class InventoryServiceImpl implements InventoryApi {
    private final StockRepository stock = new StockRepository();

    @Override
    public boolean isAvailable(Long productId) {
        return stock.level() > 0;
    }

    @Override
    public int stockLevel() {
        return stock.level();
    }
}
"""

SHIPPING_SERVICE = """package de.example.shop.shipping;

import de.example.shop.inventory.api.InventoryApi;
import org.springframework.stereotype.Service;

@Service
public class ShippingService {
    private final InventoryApi inventory;

    public ShippingService(InventoryApi inventory) {
        this.inventory = inventory;
    }

    public boolean canShip(Long productId) {
        return inventory.isAvailable(productId);
    }
}
"""

REPORT_SERVICE = """package de.example.shop.reporting;

import de.example.shop.inventory.internal.StockRepository;
import org.springframework.stereotype.Service;

@Service
public class ReportService {
    private final StockRepository stock = new StockRepository();

    public String stockReport() {
        return "stock=" + stock.level();
    }
}
"""

ORDER_SERVICE_TEST = """package de.example.shop.order;

import org.junit.jupiter.api.Test;

class OrderServiceTest {
    @Test
    void findsNothingWithoutEntityManager() {
        // placeholder: the fixture only needs a test file that references OrderService
        OrderService service = null;
    }
}
"""

README = "# Shop\n\nFixture repository for RepoScope (layered-java).\n"

SPEC = RepoSpec(
    name="layered-java",
    commits=(
        Commit(
            "2024-01-15T09:00:00+00:00",
            ALICE,
            "feat: initial shop skeleton",
            {
                "pom.xml": POM,
                "README.md": README,
                f"{P}/ShopApplication.java": APPLICATION,
                f"{P}/order/Order.java": ORDER,
                f"{P}/order/OrderController.java": ORDER_CONTROLLER,
                f"{P}/order/OrderRepository.java": ORDER_REPOSITORY,
                f"{P}/customer/Customer.java": CUSTOMER,
                f"{P}/customer/CustomerController.java": CUSTOMER_CONTROLLER,
                f"{P}/inventory/api/InventoryApi.java": INVENTORY_API,
                f"{P}/inventory/internal/StockRepository.java": STOCK_REPOSITORY,
                f"{P}/inventory/internal/InventoryServiceImpl.java": INVENTORY_SERVICE,
            },
        ),
        Commit(
            "2024-06-03T14:30:00+00:00",
            BOB,
            "feat: payments and order service",
            {
                f"{P}/payment/Payment.java": PAYMENT,
                f"{P}/payment/PaymentService.java": PAYMENT_SERVICE.replace(
                    '"missing order"', '"order not found"'
                ),
                f"{P}/payment/PaymentController.java": PAYMENT_CONTROLLER,
                f"{P}/order/OrderService.java": ORDER_SERVICE,
            },
        ),
        Commit(
            "2024-11-20T10:15:00+00:00",
            ALICE,
            "feat: customers, shipping and reporting",
            {
                f"{P}/customer/CustomerService.java": CUSTOMER_SERVICE,
                f"{P}/shipping/ShippingService.java": SHIPPING_SERVICE,
                f"{P}/reporting/ReportService.java": REPORT_SERVICE,
            },
        ),
        Commit(
            "2025-02-10T08:00:00+00:00",
            BOB,
            "fix: handle missing orders in payment",
            {f"{P}/payment/PaymentService.java": PAYMENT_SERVICE},
        ),
        Commit(
            "2025-05-05T16:45:00+00:00",
            ALICE,
            "test: order service test",
            {f"{T}/order/OrderServiceTest.java": ORDER_SERVICE_TEST},
            trailers=(("Co-authored-by", "Copilot <copilot@github.com>"),),
        ),
    ),
)
