#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/HUD.h"
#include "Quarter.generated.h"

UCLASS()
class AQuarterCharacter : public ACharacter
{
    GENERATED_BODY()
public:
    AQuarterCharacter();
    virtual void SetupPlayerInputComponent(UInputComponent* Input) override;
private:
    void Forward(float Value);
    void Side(float Value);
    void TurnStick(float Value);
    void LookStick(float Value);
};

UCLASS()
class AQuarterGameMode : public AGameModeBase
{
    GENERATED_BODY()
public:
    AQuarterGameMode();
    virtual void InitGame(const FString& MapName, const FString& Options, FString& ErrorMessage) override;
private:
    UPROPERTY() TObjectPtr<UStaticMesh> Cube;
    UPROPERTY() TObjectPtr<UStaticMesh> Cylinder;
    UPROPERTY() TObjectPtr<UMaterialInterface> BaseMaterial;
};

UCLASS()
class AQuarterHUD : public AHUD
{
    GENERATED_BODY()
public:
    virtual void DrawHUD() override;
};
