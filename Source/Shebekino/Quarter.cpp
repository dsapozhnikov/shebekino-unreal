#include "Quarter.h"

#include "Camera/CameraComponent.h"
#include "Components/CapsuleComponent.h"
#include "Components/InputComponent.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/SkyAtmosphereComponent.h"
#include "Components/SkyLightComponent.h"
#include "Engine/Canvas.h"
#include "Engine/DirectionalLight.h"
#include "Engine/Engine.h"
#include "Engine/SkyLight.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerStart.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "UObject/ConstructorHelpers.h"

IMPLEMENT_PRIMARY_GAME_MODULE(FDefaultGameModuleImpl, Shebekino, "Shebekino");

namespace
{
    // Original game coordinates are metres in the x/z plane. UE uses centimetres.
    const FVector Start(-11570, -900, 110);
    const FVector SchoolSteps(-6150, -3048, 40);
}

AQuarterCharacter::AQuarterCharacter()
{
    GetCapsuleComponent()->InitCapsuleSize(25, 78);
    GetCharacterMovement()->MaxWalkSpeed = 310;
    GetCharacterMovement()->MaxStepHeight = 32;
    auto* Camera = CreateDefaultSubobject<UCameraComponent>(TEXT("WalkingCamera"));
    Camera->SetupAttachment(GetCapsuleComponent());
    Camera->SetRelativeLocation(FVector(0, 0, 57));
    Camera->bUsePawnControlRotation = true;
    bUseControllerRotationYaw = true;
}

void AQuarterCharacter::SetupPlayerInputComponent(UInputComponent* Input)
{
    Super::SetupPlayerInputComponent(Input);
    Input->BindAxis("Forward", this, &AQuarterCharacter::Forward);
    Input->BindAxis("Side", this, &AQuarterCharacter::Side);
    Input->BindAxis("Turn", this, &APawn::AddControllerYawInput);
    Input->BindAxis("Look", this, &APawn::AddControllerPitchInput);
    Input->BindAxis("TurnStick", this, &AQuarterCharacter::TurnStick);
    Input->BindAxis("LookStick", this, &AQuarterCharacter::LookStick);
}

void AQuarterCharacter::Forward(float Value) { AddMovementInput(GetActorForwardVector(), Value); }
void AQuarterCharacter::Side(float Value) { AddMovementInput(GetActorRightVector(), Value); }
void AQuarterCharacter::TurnStick(float Value) { AddControllerYawInput(Value * 80 * GetWorld()->GetDeltaSeconds()); }
void AQuarterCharacter::LookStick(float Value) { AddControllerPitchInput(Value * 65 * GetWorld()->GetDeltaSeconds()); }

AQuarterGameMode::AQuarterGameMode()
{
    DefaultPawnClass = AQuarterCharacter::StaticClass();
    HUDClass = AQuarterHUD::StaticClass();
    static ConstructorHelpers::FObjectFinder<UStaticMesh> BoxAsset(TEXT("/Engine/BasicShapes/Cube"));
    static ConstructorHelpers::FObjectFinder<UStaticMesh> CylinderAsset(TEXT("/Engine/BasicShapes/Cylinder"));
    static ConstructorHelpers::FObjectFinder<UMaterialInterface> PaintAsset(TEXT("/Engine/BasicShapes/BasicShapeMaterial"));
    Cube = BoxAsset.Object;
    Cylinder = CylinderAsset.Object;
    BaseMaterial = PaintAsset.Object;
}

void AQuarterGameMode::InitGame(const FString& MapName, const FString& Options, FString& ErrorMessage)
{
    Super::InitGame(MapName, Options, ErrorMessage);
    UWorld* World = GetWorld();
    const FString ScenePath = FPaths::ProjectContentDir() / TEXT("Route/Quarter.json");
    FString Json;
    TArray<TSharedPtr<FJsonValue>> Groups;
    if (!FFileHelper::LoadFileToString(Json, *ScenePath) ||
        !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Json), Groups) ||
        !Cube || !Cylinder || !BaseMaterial)
    {
        UE_LOG(LogTemp, Fatal, TEXT("Could not load the quarter geometry or basic shapes: %s"), *ScenePath);
        return;
    }
    AActor* Quarter = World->SpawnActor<AActor>();
    auto* Root = NewObject<USceneComponent>(Quarter);
    Root->SetMobility(EComponentMobility::Static);
    Quarter->SetRootComponent(Root);
    Root->RegisterComponent();

    for (const auto& GroupValue : Groups)
    {
        const auto& Group = GroupValue->AsObject();
        auto* Parts = NewObject<UInstancedStaticMeshComponent>(Quarter);
        Parts->SetMobility(EComponentMobility::Static);
        Parts->SetupAttachment(Root);
        Parts->SetStaticMesh(Group->GetStringField(TEXT("mesh")) == TEXT("Cylinder") ? Cylinder.Get() : Cube.Get());
        Parts->SetCollisionProfileName(TEXT("BlockAll"));
        auto* Paint = UMaterialInstanceDynamic::Create(BaseMaterial, Parts);
        Paint->SetVectorParameterValue(TEXT("Color"), FLinearColor::FromSRGBColor(
            FColor::FromHex(Group->GetStringField(TEXT("color")))));
        Parts->SetMaterial(0, Paint);
        for (const auto& Part : Group->GetArrayField(TEXT("instances")))
        {
            const auto& A = Part->AsArray();
            const FVector Center(A[0]->AsNumber()*100, A[1]->AsNumber()*100, A[2]->AsNumber()*100);
            const FVector Size(A[3]->AsNumber(), A[4]->AsNumber(), A[5]->AsNumber());
            const FRotator Rotation(0, A[6]->AsNumber(), A[7]->AsNumber());
            Parts->AddInstance(FTransform(Rotation, Center, Size));
        }
        Quarter->AddInstanceComponent(Parts);
        Parts->RegisterComponent();
    }

    auto* Sun = World->SpawnActor<ADirectionalLight>(FVector::ZeroVector, FRotator(-48, 28, 0));
    auto* SunLight = CastChecked<UDirectionalLightComponent>(Sun->GetLightComponent());
    SunLight->SetMobility(EComponentMobility::Movable);
    SunLight->SetIntensity(4);
    SunLight->SetAtmosphereSunLight(true);
    auto* Sky = NewObject<USkyAtmosphereComponent>(Quarter);
    Sky->SetupAttachment(Root);
    Quarter->AddInstanceComponent(Sky);
    Sky->RegisterComponent();
    auto* Fill = World->SpawnActor<ASkyLight>();
    Fill->GetLightComponent()->SetMobility(EComponentMobility::Movable);
    Fill->GetLightComponent()->RecaptureSky();

    World->SpawnActor<APlayerStart>(Start, FRotator(0, -8, 0));
}

void AQuarterHUD::DrawHUD()
{
    Super::DrawHUD();
    const APlayerController* Player = GetOwningPlayerController();
    if (!Canvas || !Player || !Player->GetPawn()) return;

    const FVector ToSchool = SchoolSteps - Player->GetPawn()->GetActorLocation();
    const float Meters = ToSchool.Size2D() / 100.f;
    const float Bearing = FMath::FindDeltaAngleDegrees(Player->GetControlRotation().Yaw, ToSchool.Rotation().Yaw);
    const TCHAR* Direction = FMath::Abs(Bearing) > 140 ? TEXT("позади") :
        Bearing > 18 ? TEXT("справа") : Bearing < -18 ? TEXT("слева") : TEXT("впереди");
    const bool bAtSteps = Meters < .92f && Player->GetPawn()->GetActorLocation().Z > 96;
    const FString Goal = bAtSteps ? TEXT("Вы у входа в школу искусств · Ленина, 1") :
        FString::Printf(TEXT("Школа искусств · %d м · %s"), FMath::RoundToInt(Meters), Direction);
    DrawText(Goal, FLinearColor::White, 16, 16, GEngine->GetMediumFont());
    DrawText(TEXT("© OpenStreetMap contributors · ODbL"), FLinearColor::White,
             16, Canvas->SizeY - 24, GEngine->GetSmallFont());
}
